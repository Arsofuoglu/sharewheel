"""Business transactions of ShareWheel (Assignment 1 §2.1 and Part 3.4).

Each function is one unit of work. The JSON API (api.py) and the HTML pages
(pages.py) both call these, so a rule is written once. Expected rule
violations raise ApiError with the HTTP status from A1 (403, 404, 409, 422);
constraint and trigger errors from MySQL are translated in app.py.
"""

import datetime as dt
import math
import threading
import time
import uuid
from decimal import Decimal

import pymysql

import clock
from db import ApiError, connect, note, query, query_one, transaction

MIN_AGE_YEARS = 21            # BR-01
MIN_LICENCE_YEARS = 2         # BR-01
LEAD_MIN = dt.timedelta(minutes=15)   # BR-03: start at least 15 minutes ahead
LEAD_MAX = dt.timedelta(days=30)      # BR-03: and at most 30 days ahead
FREE_CANCEL = dt.timedelta(minutes=60)  # BR-06
NO_SHOW_GRACE = dt.timedelta(minutes=15)  # BR-07
EARLY_START = dt.timedelta(minutes=15)    # a trip may start 15 minutes early
LOW_FUEL_LIMIT = 25           # BR-10
LOW_FUEL_FEE = Decimal("150.00")
WRONG_ZONE_FEE = Decimal("250.00")  # BR-11
SUSPEND_COUNT = 3             # BR-13
SUSPEND_DAYS = 30             # BR-13
LOCK_RETRIES = 3              # A1 Part 3.4: retry deadlocks / lock timeouts


def _years_between(earlier, later):
    return later.year - earlier.year - ((later.month, later.day) < (earlier.month, earlier.day))


def _money(x):
    return Decimal(x).quantize(Decimal("0.01"))


def _int(value, field, required=True):
    if value is None or value == "":
        if required:
            raise ApiError(422, f"{field.replace('_', ' ').capitalize()} is required.")
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(422, f"{field.replace('_', ' ').capitalize()} must be a whole number.")


# ---------------------------------------------------------------------------
# Members (BR-01)
# ---------------------------------------------------------------------------
MEMBER_FIELDS = ["first_name", "last_name", "email", "phone", "birth_date",
                 "license_no", "license_issue_date"]


def register_member(data):
    """POST /auth/register: new member, status PENDING until staff verify the licence."""
    values = []
    for f in MEMBER_FIELDS:
        v = data.get(f)
        v = v.strip() if isinstance(v, str) else v
        values.append(v or None)          # empty -> NULL, so NOT NULL reports it (1048)
    if values[2]:
        values[2] = values[2].lower()
    with transaction() as cur:
        cur.execute(f"INSERT INTO Members ({', '.join(MEMBER_FIELDS)}) "
                    f"VALUES ({', '.join(['%s'] * len(MEMBER_FIELDS))})", values)
        member_id = cur.lastrowid
    return {"member_id": member_id, "status": "PENDING"}


def activate_member(member_id):
    """PATCH /members/{id}/activate: read, compute, check BR-01, then update."""
    with transaction() as cur:
        cur.execute("SELECT member_id, status, birth_date, license_issue_date, UTC_DATE() AS activation_date "
                    "FROM Members WHERE member_id = %s FOR UPDATE", (member_id,))
        m = cur.fetchone()
        if not m:
            raise ApiError(404, "Member not found.")
        if m["status"] != "PENDING":
            raise ApiError(409, f"Only a PENDING account can be activated (this one is {m['status']}).")
        age = _years_between(m["birth_date"], m["activation_date"])
        licence = _years_between(m["license_issue_date"], m["activation_date"])
        if age < MIN_AGE_YEARS or licence < MIN_LICENCE_YEARS:
            raise ApiError(422, f"Not eligible: age {age} (min {MIN_AGE_YEARS}), licence held "
                                f"{licence} years (min {MIN_LICENCE_YEARS}). The account stays PENDING.",
                           rule="BR-01")
        cur.execute("UPDATE Members SET status = 'ACTIVE', activated_at = UTC_TIMESTAMP() "
                    "WHERE member_id = %s", (member_id,))
    return {"member_id": member_id, "status": "ACTIVE", "age": age, "licence_years": licence}


def set_member_status(member_id, new_status):
    """Support actions: close an account, or reinstate a suspended member who has paid."""
    with transaction() as cur:
        cur.execute("SELECT status FROM Members WHERE member_id = %s FOR UPDATE", (member_id,))
        m = cur.fetchone()
        if not m:
            raise ApiError(404, "Member not found.")
        if new_status == "CLOSED":
            cur.execute("SELECT COUNT(*) AS n FROM Bookings WHERE member_id = %s "
                        "AND status IN ('CONFIRMED','ACTIVE')", (member_id,))
            if cur.fetchone()["n"]:
                raise ApiError(409, "The member has an open booking; cancel or finish it first.")
        elif new_status == "ACTIVE":
            if m["status"] != "SUSPENDED":
                raise ApiError(409, "Only a SUSPENDED member can be reinstated (use Activate for PENDING).")
            u = _unpaid_summary(cur, member_id)
            if u["unpaid_count"] >= SUSPEND_COUNT or u["oldest_days"] > SUSPEND_DAYS:
                raise ApiError(409, "The member still meets the suspension rule; unpaid penalties must be paid first.",
                               rule="BR-13")
        else:
            raise ApiError(422, "Unsupported status change.")
        cur.execute("UPDATE Members SET status = %s WHERE member_id = %s", (new_status, member_id))
    return {"member_id": member_id, "status": new_status}


def _unpaid_summary(cur, member_id):
    cur.execute("SELECT COUNT(*) AS unpaid_count, COALESCE(MAX(DATEDIFF(%s, issued_at)), 0) AS oldest_days "
                "FROM v_penalty_status WHERE member_id = %s AND is_paid = 0",
                (clock.now(), member_id))
    return cur.fetchone()


# ---------------------------------------------------------------------------
# Search and booking (BR-02 .. BR-05)
# ---------------------------------------------------------------------------
def _check_window(start, end):
    if start is None or end is None:
        raise ApiError(422, "Start and end time are required.")
    now = clock.now()
    if start < now + LEAD_MIN:
        raise ApiError(422, "A booking must start at least 15 minutes from now.", rule="BR-03")
    if start > now + LEAD_MAX:
        raise ApiError(422, "A booking can start at most 30 days from now.", rule="BR-03")


def free_vehicles(zone_id, start, end):
    """GET /zones/{id}/vehicles?from=&to= : AVAILABLE cars parked in the zone with no overlap."""
    if start is None or end is None or end <= start:
        raise ApiError(422, "Give a valid time window (from < to).")
    zone = query_one("SELECT zone_id, zone_name FROM ParkingZones WHERE zone_id = %s", (zone_id,))
    if not zone:
        raise ApiError(404, "Zone not found.")
    rows = query(
        "SELECT v.vehicle_id, v.plate_no, v.brand, v.model, v.fuel_type, v.seat_count, v.hourly_rate "
        "FROM Vehicles v "
        "WHERE v.current_zone_id = %s AND v.status = 'AVAILABLE' "
        "  AND NOT EXISTS (SELECT 1 FROM Bookings b WHERE b.vehicle_id = v.vehicle_id "
        "                   AND b.status IN ('CONFIRMED','ACTIVE') "
        "                   AND b.start_time < %s AND b.end_time > %s) "
        "  AND NOT EXISTS (SELECT 1 FROM Trips t JOIN Bookings b ON b.booking_id = t.booking_id "
        "                   WHERE b.vehicle_id = v.vehicle_id AND t.actual_end IS NULL) "
        "ORDER BY v.hourly_rate, v.plate_no",
        (zone_id, end, start))
    return {"zone": zone, "from": start, "to": end, "vehicles": rows}


def create_booking(member_id, vehicle_id, start, end, conn=None, pause=0.0, locking=True):
    """POST /bookings: the check-and-insert transaction of A1 Part 3.4.

    locking=False is only used by the concurrency demo to show what goes
    wrong without FOR UPDATE; that variant always rolls back.
    """
    member_id = _int(member_id, "member_id")
    vehicle_id = _int(vehicle_id, "vehicle_id")
    _check_window(start, end)
    lock = " FOR UPDATE" if locking else ""
    for attempt in range(1, LOCK_RETRIES + 2):   # first try + 3 retries
        try:
            with transaction(conn, isolation="READ COMMITTED") as cur:
                # 1. Lock parent rows in a fixed order: member first, then vehicle
                cur.execute(f"SELECT status FROM Members WHERE member_id = %s{lock}", (member_id,))
                m = cur.fetchone()
                if not m:
                    raise ApiError(404, "Member not found.")
                if m["status"] != "ACTIVE":
                    raise ApiError(403, f"Only ACTIVE members can book (this account is {m['status']}).",
                                   rule="BR-05")
                cur.execute(f"SELECT status, hourly_rate FROM Vehicles WHERE vehicle_id = %s{lock}",
                            (vehicle_id,))
                v = cur.fetchone()
                if not v:
                    raise ApiError(404, "Vehicle not found.")
                if v["status"] != "AVAILABLE":
                    raise ApiError(409, f"The vehicle is {v['status']} and cannot be booked.", rule="BR-05")
                if pause:
                    time.sleep(pause)   # concurrency demo: keep the lock a little longer
                # 2. BR-04: the member has no other open booking
                cur.execute("SELECT COUNT(*) AS n FROM Bookings "
                            "WHERE member_id = %s AND status IN ('CONFIRMED','ACTIVE')", (member_id,))
                if cur.fetchone()["n"]:
                    raise ApiError(409, "The member already has an open booking.", rule="BR-04")
                # 3. BR-02: no overlapping booking on this vehicle
                cur.execute("SELECT COUNT(*) AS n FROM Bookings "
                            "WHERE vehicle_id = %s AND status IN ('CONFIRMED','ACTIVE') "
                            "  AND start_time < %s AND end_time > %s", (vehicle_id, end, start))
                if cur.fetchone()["n"]:
                    raise ApiError(409, "The vehicle is already booked in this time window.", rule="BR-02")
                # 4. Insert; the current rate is copied into the booking (BR-08)
                cur.execute("INSERT INTO Bookings (member_id, vehicle_id, start_time, end_time, "
                            "booked_hourly_rate, status, created_at) "
                            "VALUES (%s, %s, %s, %s, %s, 'CONFIRMED', %s)",
                            (member_id, vehicle_id, start, end, v["hourly_rate"], clock.now()))
                booking_id = cur.lastrowid
                if not locking:
                    raise _DemoRollback(booking_id)
            return {"booking_id": booking_id, "member_id": member_id, "vehicle_id": vehicle_id,
                    "start_time": start, "end_time": end, "booked_hourly_rate": v["hourly_rate"],
                    "status": "CONFIRMED", "attempts": attempt}
        except pymysql.err.OperationalError as e:
            if e.args[0] in (1213, 1205) and attempt <= LOCK_RETRIES:
                continue
            raise


class _DemoRollback(Exception):
    def __init__(self, booking_id):
        self.booking_id = booking_id


def cancel_booking(booking_id):
    """Handle a member cancellation request and apply BR-06 when it is late."""
    now = clock.now()
    with transaction() as cur:
        cur.execute("SELECT booking_id, status, start_time, booked_hourly_rate "
                    "FROM Bookings WHERE booking_id = %s FOR UPDATE", (booking_id,))
        b = cur.fetchone()
        if not b:
            raise ApiError(404, "Booking not found.")
        if b["status"] != "CONFIRMED":
            raise ApiError(409, f"Only a CONFIRMED booking can be cancelled (this one is {b['status']}).",
                           rule="BR-14")
        cur.execute("UPDATE Bookings SET status = 'CANCELLED', cancelled_at = %s, cancel_reason = 'MEMBER' "
                    "WHERE booking_id = %s", (now, booking_id))
        penalty = None
        if now > b["start_time"] - FREE_CANCEL:
            minutes = int((b["start_time"] - now).total_seconds() // 60)
            amount = _money(b["booked_hourly_rate"])
            cur.execute("INSERT INTO Penalties (booking_id, penalty_type, amount, issued_at, note) "
                        "VALUES (%s, 'LATE_CANCELLATION', %s, %s, %s)",
                        (booking_id, amount, now, f"Cancelled {minutes} min before start"))
            penalty = {"penalty_id": cur.lastrowid, "type": "LATE_CANCELLATION", "amount": amount}
    return {"booking_id": booking_id, "status": "CANCELLED", "penalty": penalty}


# ---------------------------------------------------------------------------
# Trips (BR-07 .. BR-11)
# ---------------------------------------------------------------------------
def start_trip(booking_id, start_km=None, start_fuel_pct=None):
    """POST /bookings/{id}/trip. A double tap returns the existing trip (EC-2)."""
    now = clock.now()
    start_fuel_pct = _int(start_fuel_pct, "start_fuel_pct")
    start_km = _int(start_km, "start_km", required=False)
    with transaction() as cur:
        cur.execute("SELECT b.booking_id, b.status, b.start_time, b.vehicle_id, v.status AS vehicle_status "
                    "FROM Bookings b JOIN Vehicles v ON v.vehicle_id = b.vehicle_id "
                    "WHERE b.booking_id = %s FOR UPDATE", (booking_id,))
        b = cur.fetchone()
        if not b:
            raise ApiError(404, "Booking not found.")
        cur.execute("SELECT trip_id FROM Trips WHERE booking_id = %s", (booking_id,))
        existing = cur.fetchone()
        if existing:
            return {"trip_id": existing["trip_id"], "booking_id": booking_id, "already_started": True}
        if b["status"] != "CONFIRMED":
            raise ApiError(409, f"A trip can only start from a CONFIRMED booking (this one is {b['status']}).",
                           rule="BR-14")
        if now < b["start_time"] - EARLY_START:
            raise ApiError(409, "Too early: the trip can start at most 15 minutes before the booking.")
        if now > b["start_time"] + NO_SHOW_GRACE:
            raise ApiError(409, "More than 15 minutes late: the booking counts as a no-show.", rule="BR-07")
        if b["vehicle_status"] != "AVAILABLE":
            raise ApiError(409, f"The vehicle is {b['vehicle_status']}.", rule="BR-12")
        cur.execute("SELECT COUNT(*) AS n FROM Trips t JOIN Bookings x ON x.booking_id = t.booking_id "
                    "WHERE x.vehicle_id = %s AND t.actual_end IS NULL", (b["vehicle_id"],))
        if cur.fetchone()["n"]:
            raise ApiError(409, "The previous driver has not returned this car yet.")
        if start_km is None:
            cur.execute("SELECT COALESCE(MAX(t.end_km), 0) AS km FROM Trips t "
                        "JOIN Bookings x ON x.booking_id = t.booking_id WHERE x.vehicle_id = %s",
                        (b["vehicle_id"],))
            start_km = cur.fetchone()["km"]
        cur.execute("INSERT INTO Trips (booking_id, actual_start, start_km, start_fuel_pct) "
                    "VALUES (%s, %s, %s, %s)", (booking_id, now, start_km, start_fuel_pct))
        trip_id = cur.lastrowid
        cur.execute("UPDATE Bookings SET status = 'ACTIVE' WHERE booking_id = %s", (booking_id,))
    return {"trip_id": trip_id, "booking_id": booking_id, "actual_start": now,
            "start_km": start_km, "start_fuel_pct": start_fuel_pct, "already_started": False}


def end_trip(trip_id, end_km, end_fuel_pct, return_zone_id):
    """PATCH /trips/{id}/end: record the return, then issue BR-09/10/11 penalties."""
    now = clock.now()
    end_km = _int(end_km, "end_km")
    end_fuel_pct = _int(end_fuel_pct, "end_fuel_pct")
    return_zone_id = _int(return_zone_id, "return_zone_id")
    with transaction() as cur:
        cur.execute("SELECT t.trip_id, t.actual_end, b.booking_id, b.end_time, b.booked_hourly_rate, "
                    "       v.vehicle_id, v.home_zone_id "
                    "FROM Trips t JOIN Bookings b ON b.booking_id = t.booking_id "
                    "JOIN Vehicles v ON v.vehicle_id = b.vehicle_id "
                    "WHERE t.trip_id = %s FOR UPDATE", (trip_id,))
        t = cur.fetchone()
        if not t:
            raise ApiError(404, "Trip not found.")
        if t["actual_end"] is not None:
            raise ApiError(409, "This trip has already ended.")
        cur.execute("UPDATE Trips SET actual_end = %s, end_km = %s, end_fuel_pct = %s, return_zone_id = %s "
                    "WHERE trip_id = %s", (now, end_km, end_fuel_pct, return_zone_id, trip_id))
        note(f"trigger trg_trip_end_zone: vehicle {t['vehicle_id']} current_zone_id := {return_zone_id} (BR-11)")
        cur.execute("UPDATE Bookings SET status = 'COMPLETED' WHERE booking_id = %s", (t["booking_id"],))

        rate = Decimal(t["booked_hourly_rate"])
        penalties = []
        if now > t["end_time"]:                                         # BR-09
            late_min = math.ceil((now - t["end_time"]).total_seconds() / 60)
            blocks = math.ceil(late_min / 15)
            penalties.append(("LATE_RETURN", _money(blocks * rate / 2),
                              f"{late_min} min late, {blocks} block(s) x 50% of rate"))
        if end_fuel_pct < LOW_FUEL_LIMIT:                               # BR-10
            penalties.append(("LOW_FUEL", LOW_FUEL_FEE, f"Returned with {end_fuel_pct}%"))
        if return_zone_id != t["home_zone_id"]:                         # BR-11
            penalties.append(("WRONG_ZONE", WRONG_ZONE_FEE, "Returned outside the home zone"))
        issued = []
        for ptype, amount, text in penalties:
            cur.execute("INSERT INTO Penalties (booking_id, penalty_type, amount, issued_at, note) "
                        "VALUES (%s, %s, %s, %s, %s)", (t["booking_id"], ptype, amount, now, text))
            issued.append({"penalty_id": cur.lastrowid, "type": ptype, "amount": amount, "note": text})
        cur.execute("SELECT booked_blocks, trip_fee, driven_minutes, distance_km "
                    "FROM v_trip_fees WHERE trip_id = %s", (trip_id,))
        fee = cur.fetchone()
    return {"trip_id": trip_id, "booking_id": t["booking_id"], "actual_end": now,
            "fee": fee, "penalties": issued}


# ---------------------------------------------------------------------------
# Payments (BR-08, BR-13, EC-5, EC-7)
# ---------------------------------------------------------------------------
def pay(trip_id=None, penalty_id=None, method="CARD", idempotency_key=None, simulate_failure=False):
    """POST /payments. The server computes the amount; the key stops double charges."""
    trip_id = _int(trip_id, "trip_id", required=False)
    penalty_id = _int(penalty_id, "penalty_id", required=False)
    if (trip_id is None) == (penalty_id is None):
        raise ApiError(422, "Pay exactly one trip or one penalty.")
    if method not in ("CARD", "WALLET"):
        raise ApiError(422, "Method must be CARD or WALLET.")
    if not idempotency_key or len(idempotency_key) > 64:
        raise ApiError(422, "An idempotency key (max 64 characters) is required.")
    now = clock.now()
    with transaction() as cur:
        # Lock the debt first, so two requests for the same debt run one after the other
        if trip_id is not None:
            cur.execute("SELECT trip_id, actual_end FROM Trips WHERE trip_id = %s FOR UPDATE", (trip_id,))
            row = cur.fetchone()
            if not row:
                raise ApiError(404, "Trip not found.")
            if row["actual_end"] is None:
                raise ApiError(409, "The trip is still running.")
            cur.execute("SELECT trip_fee AS amount FROM v_trip_fees WHERE trip_id = %s", (trip_id,))
        else:
            cur.execute("SELECT penalty_id, amount FROM Penalties WHERE penalty_id = %s FOR UPDATE",
                        (penalty_id,))
            if not cur.fetchone():
                raise ApiError(404, "Penalty not found.")
            cur.execute("SELECT amount FROM Penalties WHERE penalty_id = %s", (penalty_id,))
        amount = cur.fetchone()["amount"]

        # EC-7: the same request arriving twice returns the first result
        cur.execute("SELECT * FROM Payments WHERE idempotency_key = %s", (idempotency_key,))
        replay = cur.fetchone()
        if replay:
            replay["replayed"] = True
            return replay

        target_col, target_id = ("trip_id", trip_id) if trip_id is not None else ("penalty_id", penalty_id)
        cur.execute(f"SELECT COUNT(*) AS n FROM Payments WHERE {target_col} = %s AND status = 'SUCCEEDED'",
                    (target_id,))
        if cur.fetchone()["n"]:
            raise ApiError(409, "This debt is already paid.")

        status = "FAILED" if simulate_failure else "SUCCEEDED"     # EC-5: a failed card is recorded too
        txn = f"SIM-{uuid.uuid4().hex[:20]}"
        cur.execute("INSERT INTO Payments (trip_id, penalty_id, amount, method, provider_txn_id, "
                    "idempotency_key, status, created_at, paid_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (trip_id, penalty_id, amount, method, txn, idempotency_key, status, now,
                     now if status == "SUCCEEDED" else None))
        payment_id = cur.lastrowid
    return {"payment_id": payment_id, "trip_id": trip_id, "penalty_id": penalty_id, "amount": amount,
            "method": method, "status": status, "provider_txn_id": txn, "replayed": False}


def member_penalties(member_id):
    """GET /members/{id}/penalties: own penalties with paid status (BR-13)."""
    member = query_one("SELECT member_id, first_name, last_name, status FROM Members WHERE member_id = %s",
                       (member_id,))
    if not member:
        raise ApiError(404, "Member not found.")
    rows = query("SELECT penalty_id, booking_id, penalty_type, amount, issued_at, days_open, is_paid "
                 "FROM v_penalty_status WHERE member_id = %s ORDER BY issued_at DESC", (member_id,))
    summary = query_one("SELECT unpaid_count, unpaid_total, oldest_unpaid_days "
                        "FROM v_member_unpaid_penalties WHERE member_id = %s", (member_id,))
    return {"member": member, "summary": summary, "penalties": rows}


# ---------------------------------------------------------------------------
# Fleet and damage (BR-11, BR-12)
# ---------------------------------------------------------------------------
def report_damage(vehicle_id, severity, description, trip_id=None, staff_id=None):
    """POST /vehicles/{id}/damage-reports. MODERATE/SEVERE fire trg_damage_maintenance."""
    trip_id = _int(trip_id, "trip_id", required=False)
    staff_id = _int(staff_id, "staff_id", required=False)
    now = clock.now()
    with transaction() as cur:
        cur.execute("SELECT vehicle_id, status FROM Vehicles WHERE vehicle_id = %s FOR UPDATE", (vehicle_id,))
        if not cur.fetchone():
            raise ApiError(404, "Vehicle not found.")
        cur.execute("INSERT INTO DamageReports (vehicle_id, trip_id, staff_id, severity, description, reported_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (vehicle_id, trip_id, staff_id, severity, (description or "").strip() or None, now))
        report_id = cur.lastrowid
        cur.execute("SELECT status FROM Vehicles WHERE vehicle_id = %s", (vehicle_id,))
        vstatus = cur.fetchone()["status"]
        cur.execute("SELECT COUNT(*) AS n FROM Bookings WHERE vehicle_id = %s AND status = 'CANCELLED' "
                    "AND cancelled_at = %s AND cancel_reason = 'VEHICLE_UNAVAILABLE'", (vehicle_id, now))
        cancelled = cur.fetchone()["n"]
    if severity in ("MODERATE", "SEVERE"):
        note(f"trigger trg_damage_maintenance: vehicle {vehicle_id} -> {vstatus}, "
             f"{cancelled} future booking(s) cancelled (BR-12)")
    return {"report_id": report_id, "vehicle_id": vehicle_id, "vehicle_status": vstatus,
            "cancelled_bookings": cancelled}


def resolve_damage(report_id, staff_id):
    """PATCH /damage-reports/{id}/resolve: only an active TECHNICIAN (BR-12)."""
    staff_id = _int(staff_id, "staff_id")
    now = clock.now()
    with transaction(isolation="READ COMMITTED") as cur:
        cur.execute("SELECT staff_role, is_active FROM Staff WHERE staff_id = %s", (staff_id,))
        s = cur.fetchone()
        if not s:
            raise ApiError(404, "Staff member not found.")
        if s["staff_role"] != "TECHNICIAN" or not s["is_active"]:
            raise ApiError(403, "Only an active technician can resolve a damage report.", rule="BR-12")
        cur.execute("SELECT vehicle_id FROM DamageReports WHERE report_id = %s", (report_id,))
        r = cur.fetchone()
        if not r:
            raise ApiError(404, "Damage report not found.")
        vehicle_id = r["vehicle_id"]
        # Match report_damage's lock order before the resolution trigger runs.
        cur.execute("SELECT status FROM Vehicles WHERE vehicle_id = %s FOR UPDATE", (vehicle_id,))
        previous_status = cur.fetchone()["status"]
        cur.execute("SELECT resolved_at FROM DamageReports WHERE report_id = %s AND vehicle_id = %s FOR UPDATE",
                    (report_id, vehicle_id))
        report = cur.fetchone()
        if not report:
            raise ApiError(404, "Damage report not found for this vehicle.")
        if report["resolved_at"] is not None:
            raise ApiError(409, "This report is already resolved.")
        cur.execute("UPDATE DamageReports SET resolved_at = %s, staff_id = %s WHERE report_id = %s",
                    (now, staff_id, report_id))
        cur.execute("SELECT COUNT(*) AS n FROM DamageReports WHERE vehicle_id = %s AND resolved_at IS NULL",
                    (vehicle_id,))
        still_open = cur.fetchone()["n"]
        cur.execute("SELECT status FROM Vehicles WHERE vehicle_id = %s", (vehicle_id,))
        released = previous_status == "MAINTENANCE" and cur.fetchone()["status"] == "AVAILABLE"
    if released:
        note(f"trigger trg_damage_release: vehicle {vehicle_id} -> AVAILABLE (BR-12)")
    return {"report_id": report_id, "vehicle_id": vehicle_id, "open_reports_left": still_open,
            "vehicle_released": released}


def relocate_vehicle(vehicle_id, zone_id):
    """PATCH /vehicles/{id}/relocate: staff move a car (usually back home, BR-11)."""
    zone_id = _int(zone_id, "zone_id")
    with transaction() as cur:
        cur.execute("SELECT vehicle_id FROM Vehicles WHERE vehicle_id = %s FOR UPDATE", (vehicle_id,))
        if not cur.fetchone():
            raise ApiError(404, "Vehicle not found.")
        cur.execute("SELECT COUNT(*) AS n FROM Trips t JOIN Bookings b ON b.booking_id = t.booking_id "
                    "WHERE b.vehicle_id = %s AND t.actual_end IS NULL", (vehicle_id,))
        if cur.fetchone()["n"]:
            raise ApiError(409, "The car is on a trip right now.")
        cur.execute("UPDATE Vehicles SET current_zone_id = %s WHERE vehicle_id = %s", (zone_id, vehicle_id))
    return {"vehicle_id": vehicle_id, "current_zone_id": zone_id}


def fleet_status():
    """GET /admin/fleet-status"""
    return {"vehicles": query("SELECT * FROM v_fleet_status ORDER BY vehicle_id"),
            "zones": query("SELECT * FROM v_zone_occupancy ORDER BY zone_id")}


# ---------------------------------------------------------------------------
# Scheduled jobs (BR-07, BR-13), run on demand in the demo
# ---------------------------------------------------------------------------
def run_scheduled_jobs():
    now = clock.now()
    no_shows, suspended = [], []
    with transaction() as cur:
        # BR-07: not started within 15 minutes -> NO_SHOW + 2 x rate
        cur.execute("SELECT b.booking_id, b.booked_hourly_rate FROM Bookings b "
                    "LEFT JOIN Trips t ON t.booking_id = b.booking_id "
                    "WHERE b.status = 'CONFIRMED' AND t.trip_id IS NULL AND b.start_time < %s "
                    "FOR UPDATE", (now - NO_SHOW_GRACE,))
        for b in cur.fetchall():
            cur.execute("UPDATE Bookings SET status = 'NO_SHOW' WHERE booking_id = %s", (b["booking_id"],))
            amount = _money(2 * Decimal(b["booked_hourly_rate"]))
            cur.execute("INSERT INTO Penalties (booking_id, penalty_type, amount, issued_at, note) "
                        "VALUES (%s, 'NO_SHOW', %s, %s, 'Trip not started within 15 minutes')",
                        (b["booking_id"], amount, now))
            no_shows.append({"booking_id": b["booking_id"], "penalty": amount})

        # BR-13: 3+ unpaid penalties, or one unpaid for more than 30 days -> SUSPENDED
        cur.execute("SELECT m.member_id, COUNT(*) AS unpaid, MAX(DATEDIFF(%s, ps.issued_at)) AS oldest "
                    "FROM Members m JOIN v_penalty_status ps ON ps.member_id = m.member_id AND ps.is_paid = 0 "
                    "WHERE m.status = 'ACTIVE' GROUP BY m.member_id "
                    "HAVING unpaid >= %s OR oldest > %s", (now, SUSPEND_COUNT, SUSPEND_DAYS))
        for m in cur.fetchall():
            cur.execute("UPDATE Members SET status = 'SUSPENDED' WHERE member_id = %s", (m["member_id"],))
            n = cur.execute("UPDATE Bookings SET status = 'CANCELLED', cancelled_at = %s, "
                            "cancel_reason = 'MEMBER_SUSPENDED' "
                            "WHERE member_id = %s AND status = 'CONFIRMED' AND start_time > %s",
                            (now, m["member_id"], now))
            suspended.append({"member_id": m["member_id"], "unpaid": m["unpaid"],
                              "oldest_days": m["oldest"], "bookings_cancelled": n})
    return {"run_at": now, "no_shows": no_shows, "suspended": suspended}


# ---------------------------------------------------------------------------
# Concurrency demo (A1 Part 3.4): two members book the same car at once
# ---------------------------------------------------------------------------
def race_demo(vehicle_id, member_a, member_b, start, end, locking=True):
    results = {}

    def worker(label, member_id, delay):
        threading.current_thread().sql_label = f"race {label} (member {member_id})"
        time.sleep(delay)
        conn = connect()
        t0 = time.perf_counter()
        try:
            r = create_booking(member_id, vehicle_id, start, end, conn=conn, pause=1.5, locking=locking)
            results[label] = {"status": 201, "result": r}
        except _DemoRollback as e:
            results[label] = {"status": 201, "result": {"booking_id": e.booking_id},
                              "note": "inserted, then rolled back by the demo"}
        except ApiError as e:
            results[label] = {"status": e.status, "error": e.message, "rule": e.rule}
        except pymysql.err.MySQLError as e:
            results[label] = {"status": 500, "error": f"{e.args[0]}: {e.args[1]}"}
        finally:
            results.setdefault(label, {})["seconds"] = round(time.perf_counter() - t0, 2)
            conn.close()

    a = threading.Thread(target=worker, args=("A", member_a, 0))
    b = threading.Thread(target=worker, args=("B", member_b, 0.2))
    a.start(); b.start(); a.join(); b.join()

    # Clean up so the demo can be repeated: remove the booking the winner committed.
    if locking:
        made = [r["result"]["booking_id"] for r in results.values()
                if r.get("status") == 201 and "note" not in r]
        if made:
            conn = connect()
            try:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM Bookings WHERE booking_id IN (%s)" % ",".join(["%s"] * len(made)), made)
            finally:
                conn.close()
    return {"locking": locking, "vehicle_id": vehicle_id, "A": results.get("A"), "B": results.get("B")}
