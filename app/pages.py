"""HTML pages: dashboard, CRUD screens, the booking workflow, the member
phone app and the lab page used in the live defense."""

import datetime as dt
import math
import uuid

import pymysql
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import clock
import services
from db import SQL_LOG, ApiError, execute, query, query_one, translate

pages = Blueprint("pages", __name__)


# ---------------------------------------------------------------------------
# Generic CRUD for the master-data tables
# ---------------------------------------------------------------------------
def F(name, label, type="text", options=None, create_only=False, step=None, hint=None):
    return {"name": name, "label": label, "type": type, "options": options,
            "create_only": create_only, "step": step, "hint": hint}


def zone_options():
    return [(z["zone_id"], z["zone_name"]) for z in
            query("SELECT zone_id, zone_name FROM ParkingZones ORDER BY zone_name")]


def enum(*values):
    return [(v, v.replace("_", " ").title()) for v in values]


ENTITIES = {
    "members": {
        "title": "Members", "singular": "member", "table": "Members", "pk": "member_id",
        "list_sql": "SELECT m.member_id, CONCAT(m.first_name, ' ', m.last_name) AS name, m.email, m.phone, "
                    "m.birth_date, m.license_issue_date, m.status, u.unpaid_count, u.unpaid_total "
                    "FROM Members m JOIN v_member_unpaid_penalties u ON u.member_id = m.member_id "
                    "ORDER BY m.member_id DESC",
        "columns": [("member_id", "#", None), ("name", "Name", None), ("email", "E-mail", None),
                    ("phone", "Phone", None), ("birth_date", "Born", "date"),
                    ("license_issue_date", "Licence since", "date"), ("status", "Status", "status"),
                    ("unpaid_count", "Unpaid", "count"), ("unpaid_total", "Owed", "money")],
        "fields": [F("first_name", "First name"), F("last_name", "Last name"),
                   F("email", "E-mail", "email"), F("phone", "Phone", hint="e.g. +905321234567"),
                   F("birth_date", "Birth date", "date"), F("license_no", "Licence no"),
                   F("license_issue_date", "Licence issue date", "date")],
        "note": "New members start as PENDING. Activate checks BR-01 (age 21+, licence 2+ years).",
    },
    "vehicles": {
        "title": "Vehicles", "singular": "vehicle", "table": "Vehicles", "pk": "vehicle_id",
        "list_sql": "SELECT v.vehicle_id, v.plate_no, CONCAT(v.brand, ' ', v.model) AS car, v.model_year, "
                    "v.fuel_type, v.seat_count, v.hourly_rate, v.status, fs.home_zone, fs.current_zone, "
                    "fs.away_from_home, fs.in_use, v.home_zone_id "
                    "FROM Vehicles v JOIN v_fleet_status fs ON fs.vehicle_id = v.vehicle_id "
                    "ORDER BY v.vehicle_id DESC",
        "columns": [("vehicle_id", "#", None), ("plate_no", "Plate", "mono"), ("car", "Car", None),
                    ("model_year", "Year", None), ("fuel_type", "Fuel", "enum"), ("seat_count", "Seats", None),
                    ("hourly_rate", "Rate / h", "money"), ("status", "Status", "status"),
                    ("home_zone", "Home zone", None), ("current_zone", "Now in", "zone")],
        "fields": [F("plate_no", "Plate no", hint="e.g. 34 ABC 123"), F("vin", "VIN", hint="17 characters"),
                   F("brand", "Brand"), F("model", "Model"), F("model_year", "Model year", "number"),
                   F("fuel_type", "Fuel type", "select", enum("GASOLINE", "DIESEL", "HYBRID", "ELECTRIC")),
                   F("seat_count", "Seats", "number"), F("hourly_rate", "Hourly rate (TRY)", "number", step="0.01"),
                   F("home_zone_id", "Home zone", "select", zone_options),
                   F("current_zone_id", "Parked in", "select", zone_options, create_only=True,
                     hint="Later moves go through Relocate (BR-11).")],
        "note": "Status changes come from damage reports (BR-12) or Retire; a car with bookings is retired, not deleted.",
    },
    "zones": {
        "title": "Parking zones", "singular": "zone", "table": "ParkingZones", "pk": "zone_id",
        "list_sql": "SELECT z.zone_id, z.zone_name, z.district, z.city, z.capacity, o.parked_vehicles, "
                    "o.occupancy_pct FROM ParkingZones z JOIN v_zone_occupancy o ON o.zone_id = z.zone_id "
                    "ORDER BY z.zone_name",
        "columns": [("zone_id", "#", None), ("zone_name", "Name", None), ("district", "District", None),
                    ("city", "City", None), ("capacity", "Capacity", None),
                    ("parked_vehicles", "Parked", None), ("occupancy_pct", "Occupancy", "pct")],
        "fields": [F("zone_name", "Name"), F("district", "District"), F("city", "City"),
                   F("latitude", "Latitude", "number", step="0.000001"),
                   F("longitude", "Longitude", "number", step="0.000001"),
                   F("capacity", "Capacity", "number")],
        "note": "Occupancy is computed by the v_zone_occupancy view, never stored.",
    },
    "staff": {
        "title": "Staff", "singular": "staff member", "table": "Staff", "pk": "staff_id",
        "list_sql": "SELECT staff_id, full_name, email, staff_role, is_active FROM Staff ORDER BY staff_id DESC",
        "columns": [("staff_id", "#", None), ("full_name", "Name", None), ("email", "E-mail", None),
                    ("staff_role", "Role", "enum"), ("is_active", "Active", "bool")],
        "fields": [F("full_name", "Full name"), F("email", "E-mail", "email"),
                   F("staff_role", "Role", "select",
                     enum("FLEET_OPERATOR", "TECHNICIAN", "SUPPORT_AGENT", "FINANCE_AUDITOR")),
                   F("is_active", "Active", "select", [("1", "Yes"), ("0", "No")])],
        "note": "Only an active TECHNICIAN can resolve damage reports (BR-12).",
    },
}


def _entity(key):
    ent = ENTITIES.get(key)
    if not ent:
        abort(404)
    return ent


def _fields(ent, creating):
    out = []
    for f in ent["fields"]:
        if f["create_only"] and not creating:
            continue
        f = dict(f)
        if callable(f["options"]):
            f["options"] = f["options"]()
        out.append(f)
    return out


def _form_values(fields):
    values = {}
    for f in fields:
        v = request.form.get(f["name"], "").strip()
        if f["type"] == "email":
            v = v.lower()
        values[f["name"]] = v if v != "" else None   # empty -> NULL so NOT NULL reports it
    return values


def _error_dict(e):
    if isinstance(e, pymysql.err.MySQLError):
        e = translate(e)
    return {"text": e.message, "rule": e.rule, "code": e.mysql_code, "raw": e.mysql_message, "status": e.status}


@pages.get("/<any(members,vehicles,zones,staff):key>")
def entity_list(key):
    ent = _entity(key)
    return render_template("list.html", key=key, ent=ent, rows=query(ent["list_sql"]),
                           zones=zone_options() if key == "vehicles" else None)


@pages.route("/<any(members,vehicles,zones,staff):key>/new", methods=["GET", "POST"])
def entity_new(key):
    ent = _entity(key)
    fields = _fields(ent, creating=True)
    values, error = {}, None
    if request.method == "POST":
        values = _form_values(fields)
        try:
            if key == "members":
                new_id = services.register_member(values)["member_id"]
            else:
                cols = list(values)
                new_id = execute(f"INSERT INTO {ent['table']} ({', '.join(cols)}) "
                                 f"VALUES ({', '.join(['%s'] * len(cols))})", [values[c] for c in cols])
            flash({"text": f"Saved {ent['singular']} #{new_id}."}, "ok")
            return redirect(url_for("pages.entity_list", key=key))
        except (ApiError, pymysql.err.MySQLError) as e:
            error = _error_dict(e)
    return render_template("form.html", key=key, ent=ent, fields=fields, values=values, error=error,
                           creating=True)


@pages.route("/<any(members,vehicles,zones,staff):key>/<int:row_id>/edit", methods=["GET", "POST"])
def entity_edit(key, row_id):
    ent = _entity(key)
    fields = _fields(ent, creating=False)
    row = query_one(f"SELECT * FROM {ent['table']} WHERE {ent['pk']} = %s", (row_id,))
    if not row:
        abort(404)
    values, error = {k: ("" if v is None else str(int(v)) if isinstance(v, bool) else str(v))
                     for k, v in row.items()}, None
    if request.method == "POST":
        values = _form_values(fields)
        try:
            cols = list(values)
            execute(f"UPDATE {ent['table']} SET {', '.join(c + ' = %s' for c in cols)} "
                    f"WHERE {ent['pk']} = %s", [values[c] for c in cols] + [row_id])
            flash({"text": f"Updated {ent['singular']} #{row_id}."}, "ok")
            return redirect(url_for("pages.entity_list", key=key))
        except (ApiError, pymysql.err.MySQLError) as e:
            error = _error_dict(e)
    return render_template("form.html", key=key, ent=ent, fields=fields, values=values, error=error,
                           creating=False, row_id=row_id)


@pages.post("/<any(members,vehicles,zones,staff):key>/<int:row_id>/delete")
def entity_delete(key, row_id):
    ent = _entity(key)
    n = execute(f"DELETE FROM {ent['table']} WHERE {ent['pk']} = %s", (row_id,))
    flash({"text": f"Deleted {ent['singular']} #{row_id}." if n else "Nothing to delete."}, "ok")
    return redirect(url_for("pages.entity_list", key=key))


# --- row actions ------------------------------------------------------------
@pages.post("/members/<int:member_id>/<any(activate,close,reinstate):action>")
def member_action(member_id, action):
    if action == "activate":
        r = services.activate_member(member_id)
        flash({"text": f"Member #{member_id} is ACTIVE (age {r['age']}, licence {r['licence_years']} years)."}, "ok")
    else:
        services.set_member_status(member_id, "CLOSED" if action == "close" else "ACTIVE")
        flash({"text": f"Member #{member_id} is {'CLOSED' if action == 'close' else 'ACTIVE again'}."}, "ok")
    return redirect(request.referrer or url_for("pages.entity_list", key="members"))


@pages.post("/vehicles/<int:vehicle_id>/relocate")
def vehicle_relocate(vehicle_id):
    services.relocate_vehicle(vehicle_id, request.form.get("zone_id"))
    flash({"text": f"Vehicle #{vehicle_id} moved."}, "ok")
    return redirect(request.referrer or url_for("pages.entity_list", key="vehicles"))


@pages.post("/vehicles/<int:vehicle_id>/retire")
def vehicle_retire(vehicle_id):
    open_b = query_one("SELECT COUNT(*) AS n FROM Bookings WHERE vehicle_id = %s "
                       "AND status IN ('CONFIRMED','ACTIVE')", (vehicle_id,))["n"]
    if open_b:
        raise ApiError(409, "The vehicle has open bookings; it cannot be retired yet.")
    execute("UPDATE Vehicles SET status = 'RETIRED' WHERE vehicle_id = %s", (vehicle_id,))
    flash({"text": f"Vehicle #{vehicle_id} retired."}, "ok")
    return redirect(request.referrer or url_for("pages.entity_list", key="vehicles"))


# ---------------------------------------------------------------------------
# Bookings and trips
# ---------------------------------------------------------------------------
def _default_start():
    t = clock.to_local(clock.now()) + dt.timedelta(minutes=30)
    return t.replace(minute=(t.minute // 15) * 15, second=0)


@pages.get("/bookings")
def bookings():
    status = request.args.get("status", "")
    where = "WHERE b.status = %s" if status else ""
    rows = query("SELECT b.booking_id, b.start_time, b.end_time, b.status, b.booked_hourly_rate, "
                 "CONCAT(m.first_name, ' ', m.last_name) AS member, v.plate_no, "
                 "CONCAT(v.brand, ' ', v.model) AS car, f.trip_fee, f.is_paid, "
                 "(SELECT COUNT(*) FROM Penalties p WHERE p.booking_id = b.booking_id) AS penalties "
                 "FROM Bookings b JOIN Members m ON m.member_id = b.member_id "
                 "JOIN Vehicles v ON v.vehicle_id = b.vehicle_id "
                 "LEFT JOIN Trips t ON t.booking_id = b.booking_id "
                 "LEFT JOIN v_trip_fees f ON f.trip_id = t.trip_id "
                 f"{where} ORDER BY b.start_time DESC LIMIT 200", (status,) if status else None)
    members = query("SELECT member_id, CONCAT(first_name, ' ', last_name) AS name FROM Members "
                    "WHERE status = 'ACTIVE' ORDER BY first_name")
    vehicles = query("SELECT v.vehicle_id, v.plate_no, v.brand, v.model, v.hourly_rate, z.zone_name "
                     "FROM Vehicles v JOIN ParkingZones z ON z.zone_id = v.current_zone_id "
                     "WHERE v.status = 'AVAILABLE' ORDER BY z.zone_name, v.plate_no")
    return render_template("bookings.html", rows=rows, status=status, members=members, vehicles=vehicles,
                           default_start=_default_start().strftime("%Y-%m-%dT%H:%M"))


@pages.post("/bookings/new")
def booking_new():
    try:
        start = clock.parse_local(request.form.get("start_time"))
        hours = float(request.form.get("hours") or 0)
    except ValueError:
        raise ApiError(422, "Enter a valid start time and duration.")
    end = start + dt.timedelta(hours=hours) if start else None
    r = services.create_booking(request.form.get("member_id"), request.form.get("vehicle_id"), start, end)
    flash({"text": f"Booking #{r['booking_id']} confirmed at {r['booked_hourly_rate']} TRY/h."}, "ok")
    return redirect(url_for("pages.booking_detail", booking_id=r["booking_id"]))


@pages.get("/bookings/<int:booking_id>")
def booking_detail(booking_id):
    b = query_one("SELECT b.*, CONCAT(m.first_name, ' ', m.last_name) AS member, m.status AS member_status, "
                  "v.plate_no, CONCAT(v.brand, ' ', v.model) AS car, v.home_zone_id, v.status AS vehicle_status, "
                  "hz.zone_name AS home_zone "
                  "FROM Bookings b JOIN Members m ON m.member_id = b.member_id "
                  "JOIN Vehicles v ON v.vehicle_id = b.vehicle_id "
                  "JOIN ParkingZones hz ON hz.zone_id = v.home_zone_id WHERE b.booking_id = %s", (booking_id,))
    if not b:
        abort(404)
    trip = query_one("SELECT t.*, z.zone_name AS return_zone FROM Trips t "
                     "LEFT JOIN ParkingZones z ON z.zone_id = t.return_zone_id WHERE t.booking_id = %s",
                     (booking_id,))
    fee = query_one("SELECT * FROM v_trip_fees WHERE trip_id = %s", (trip["trip_id"],)) if trip else None
    penalties = query("SELECT ps.*, p.note FROM v_penalty_status ps JOIN Penalties p ON p.penalty_id = ps.penalty_id "
                      "WHERE ps.booking_id = %s ORDER BY ps.penalty_id", (booking_id,))
    payments = query("SELECT * FROM Payments WHERE trip_id = %s OR penalty_id IN "
                     "(SELECT penalty_id FROM Penalties WHERE booking_id = %s) ORDER BY payment_id",
                     (trip["trip_id"] if trip else 0, booking_id))
    return render_template("booking.html", b=b, trip=trip, fee=fee, penalties=penalties, payments=payments,
                           zones=query("SELECT zone_id, zone_name, capacity, parked_vehicles FROM v_zone_occupancy "
                                       "ORDER BY zone_name"), new_key=uuid.uuid4().hex, now=clock.now())


@pages.post("/bookings/<int:booking_id>/cancel")
def booking_cancel(booking_id):
    r = services.cancel_booking(booking_id)
    p = r["penalty"]
    flash({"text": f"Booking #{booking_id} cancelled" +
                   (f" with a late-cancellation penalty of {p['amount']} TRY." if p else " free of charge."),
           "rule": "BR-06"}, "ok")
    return redirect(url_for("pages.booking_detail", booking_id=booking_id))


@pages.post("/bookings/<int:booking_id>/start")
def booking_start(booking_id):
    r = services.start_trip(booking_id, request.form.get("start_km"), request.form.get("start_fuel_pct"))
    flash({"text": f"Trip #{r['trip_id']} " + ("was already running (EC-2)." if r["already_started"]
                                               else "started; the car is unlocked.")}, "ok")
    return redirect(url_for("pages.booking_detail", booking_id=booking_id))


@pages.post("/trips/<int:trip_id>/end")
def trip_end(trip_id):
    r = services.end_trip(trip_id, request.form.get("end_km"), request.form.get("end_fuel_pct"),
                          request.form.get("return_zone_id"))
    pen = ", ".join(f"{p['type']} {p['amount']} TRY" for p in r["penalties"]) or "no penalties"
    flash({"text": f"Trip ended. Fee {r['fee']['trip_fee']} TRY; {pen}.", "rule": "BR-08..11"}, "ok")
    return redirect(url_for("pages.booking_detail", booking_id=r["booking_id"]))


@pages.post("/pay")
def pay():
    f = request.form
    r = services.pay(f.get("trip_id"), f.get("penalty_id"), f.get("method", "CARD"),
                     f.get("idempotency_key"), f.get("simulate_failure") == "1")
    if r.get("replayed"):
        text = f"Same request received again: returned payment #{r['payment_id']} instead of charging twice (EC-7)."
    elif r["status"] == "FAILED":
        text = f"Card declined: payment #{r['payment_id']} recorded as FAILED; the debt stays open (EC-5)."
    else:
        text = f"Paid {r['amount']} TRY (payment #{r['payment_id']})."
    flash({"text": text}, "ok" if r["status"] == "SUCCEEDED" else "error")
    return redirect(f.get("next") or request.referrer or url_for("pages.payments"))


@pages.get("/payments")
def payments():
    debts_trips = query("SELECT f.trip_id, f.booking_id, f.trip_fee AS amount, "
                        "CONCAT(m.first_name, ' ', m.last_name) AS member "
                        "FROM v_trip_fees f JOIN Trips t ON t.trip_id = f.trip_id "
                        "JOIN Members m ON m.member_id = f.member_id "
                        "WHERE f.is_paid = 0 AND t.actual_end IS NOT NULL ORDER BY f.trip_id")
    debts_pen = query("SELECT ps.penalty_id, ps.booking_id, ps.penalty_type, ps.amount, ps.days_open, "
                      "CONCAT(m.first_name, ' ', m.last_name) AS member "
                      "FROM v_penalty_status ps JOIN Members m ON m.member_id = ps.member_id "
                      "WHERE ps.is_paid = 0 ORDER BY ps.issued_at")
    rows = query("SELECT * FROM Payments ORDER BY payment_id DESC LIMIT 100")
    return render_template("payments.html", debts_trips=debts_trips, debts_pen=debts_pen, rows=rows,
                           key=uuid.uuid4().hex)


# ---------------------------------------------------------------------------
# Damage reports
# ---------------------------------------------------------------------------
@pages.get("/damage")
def damage():
    rows = query("SELECT d.*, v.plate_no, CONCAT(v.brand, ' ', v.model) AS car, s.full_name AS staff "
                 "FROM DamageReports d JOIN Vehicles v ON v.vehicle_id = d.vehicle_id "
                 "LEFT JOIN Staff s ON s.staff_id = d.staff_id ORDER BY d.resolved_at IS NULL DESC, d.report_id DESC")
    vehicles = query("SELECT vehicle_id, plate_no, CONCAT(brand, ' ', model) AS car, status FROM Vehicles "
                     "WHERE status <> 'RETIRED' ORDER BY plate_no")
    staff = query("SELECT staff_id, full_name, staff_role FROM Staff WHERE is_active ORDER BY full_name")
    return render_template("damage.html", rows=rows, vehicles=vehicles, staff=staff,
                           pre_vehicle=request.args.get("vehicle_id", type=int))


@pages.post("/damage/new")
def damage_new():
    f = request.form
    vehicle_id = int(f.get("vehicle_id") or 0)
    r = services.report_damage(vehicle_id, f.get("severity"), f.get("description"),
                               f.get("trip_id"), f.get("staff_id"))
    text = f"Report #{r['report_id']} saved. Vehicle is {r['vehicle_status']}"
    if r["cancelled_bookings"]:
        text += f"; {r['cancelled_bookings']} future booking(s) cancelled by the trigger"
    flash({"text": text + ".", "rule": "BR-12"}, "ok")
    return redirect(url_for("pages.damage"))


@pages.post("/damage/<int:report_id>/resolve")
def damage_resolve(report_id):
    r = services.resolve_damage(report_id, request.form.get("staff_id"))
    text = f"Report #{report_id} resolved."
    text += " The vehicle is AVAILABLE again." if r["vehicle_released"] else \
        f" {r['open_reports_left']} open report(s) left on the vehicle." if r["open_reports_left"] else ""
    flash({"text": text, "rule": "BR-12"}, "ok")
    return redirect(url_for("pages.damage"))


# ---------------------------------------------------------------------------
# Dashboard (reads the Conger views)
# ---------------------------------------------------------------------------
@pages.get("/")
def dashboard():
    now = clock.now()
    k = query_one(
        "SELECT (SELECT COUNT(*) FROM Members WHERE status = 'ACTIVE') AS members_active, "
        "       (SELECT COUNT(*) FROM Members WHERE status = 'PENDING') AS members_pending, "
        "       (SELECT COUNT(*) FROM Members WHERE status = 'SUSPENDED') AS members_suspended, "
        "       (SELECT COUNT(*) FROM v_fleet_status WHERE status = 'AVAILABLE' AND in_use = 0) AS cars_free, "
        "       (SELECT COUNT(*) FROM v_fleet_status WHERE in_use = 1) AS cars_in_use, "
        "       (SELECT COUNT(*) FROM v_fleet_status WHERE status = 'MAINTENANCE') AS cars_maintenance, "
        "       (SELECT COUNT(*) FROM v_fleet_status WHERE away_from_home = 1 AND in_use = 0) AS cars_away, "
        "       (SELECT COUNT(*) FROM Bookings WHERE status = 'CONFIRMED') AS bookings_upcoming, "
        "       (SELECT COALESCE(SUM(amount), 0) FROM Payments WHERE status = 'SUCCEEDED') AS revenue, "
        "       (SELECT COALESCE(SUM(unpaid_total), 0) FROM v_member_unpaid_penalties) AS penalties_open")
    zones = query("SELECT * FROM v_zone_occupancy ORDER BY occupancy_pct DESC, zone_name")
    this_week = now.date() - dt.timedelta(days=now.weekday())         # Monday
    since = this_week - dt.timedelta(weeks=13)
    pay_rows = query("SELECT DATE(paid_at) - INTERVAL WEEKDAY(paid_at) DAY AS week_start, "
                     "SUM(CASE WHEN trip_id IS NOT NULL THEN amount ELSE 0 END) AS trips, "
                     "SUM(CASE WHEN penalty_id IS NOT NULL THEN amount ELSE 0 END) AS penalties "
                     "FROM Payments WHERE status = 'SUCCEEDED' AND paid_at >= %s GROUP BY week_start", (since,))
    by_week = {r["week_start"]: r for r in pay_rows}
    weeks = []
    for i in range(14):
        d = since + dt.timedelta(weeks=i)
        r = by_week.get(d, {})
        weeks.append({"d": d, "trips": float(r.get("trips") or 0), "penalties": float(r.get("penalties") or 0)})
    chart = _revenue_chart(weeks)
    risky = query("SELECT * FROM v_member_unpaid_penalties WHERE unpaid_count > 0 "
                  "ORDER BY unpaid_count DESC, oldest_unpaid_days DESC LIMIT 8")
    away = query("SELECT * FROM v_fleet_status WHERE away_from_home = 1 AND in_use = 0 ORDER BY vehicle_id LIMIT 8")
    trips = query("SELECT f.*, v.plate_no, CONCAT(m.first_name, ' ', m.last_name) AS member, t.actual_end "
                  "FROM v_trip_fees f JOIN Trips t ON t.trip_id = f.trip_id "
                  "JOIN Vehicles v ON v.vehicle_id = f.vehicle_id JOIN Members m ON m.member_id = f.member_id "
                  "ORDER BY t.actual_start DESC LIMIT 8")
    return render_template("dashboard.html", k=k, zones=zones, chart=chart, risky=risky, away=away,
                           trips=trips, zone_choices=zone_options())


def _nice_ceiling(x):
    if x <= 0:
        return 100
    mag = 10 ** math.floor(math.log10(x))
    for m in (1, 2, 2.5, 5, 10):
        if m * mag >= x:
            return m * mag
    return 10 * mag


def _top_rounded(x, y, w, h, r=4):
    """Bar path with a rounded data end (top) and a square baseline."""
    r = min(r, h, w / 2)
    return (f"M{x:.1f},{y + h:.1f} L{x:.1f},{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} "
            f"L{x + w - r:.1f},{y:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} L{x + w:.1f},{y + h:.1f} Z")


def _revenue_chart(weeks, width=640, height=210, left=56, bottom=26, top=8):
    """Stacked weekly bars (trip fees, penalties) as SVG geometry; one shared y-axis."""
    plot_h = height - bottom - top
    top_val = _nice_ceiling(max((d["trips"] + d["penalties"]) for d in weeks))
    ticks = [{"v": top_val * i / 4, "y": top + plot_h - plot_h * i / 4} for i in range(5)]
    slot = (width - left) / len(weeks)
    bw = min(28, slot * 0.6)
    bars = []
    for i, d in enumerate(weeks):
        x = left + slot * i + (slot - bw) / 2
        base = top + plot_h
        segs = []
        parts = [("trips", "var(--series-1)", d["trips"]), ("penalties", "var(--series-2)", d["penalties"])]
        drawn = [p for p in parts if p[2] > 0]
        for j, (name, color, v) in enumerate(drawn):
            h = plot_h * v / top_val
            gap = 2 if j > 0 else 0                       # 2px surface gap between stacked segments
            y = base - h
            is_top = j == len(drawn) - 1
            segs.append({"color": color, "path": _top_rounded(x, y, bw, max(h - gap, 0.5), 4 if is_top else 0)})
            base = y
        bars.append({"x": x, "w": bw, "slot_x": left + slot * i, "slot_w": slot, "segs": segs,
                     "label": d["d"].strftime("%d.%m"), "show_label": i % 2 == len(weeks) % 2 or i == len(weeks) - 1,
                     "tip": f"<b>Week of {d['d'].strftime('%d.%m.%Y')}</b><br>Trip fees {d['trips']:,.2f} TRY"
                            f"<br>Penalties {d['penalties']:,.2f} TRY"})
    return {"width": width, "height": height, "left": left, "top": top, "plot_h": plot_h,
            "ticks": ticks, "bars": bars, "total": sum(d["trips"] + d["penalties"] for d in weeks)}


# ---------------------------------------------------------------------------
# Member phone app (calls the JSON API, like a real mobile client)
# ---------------------------------------------------------------------------
@pages.get("/app")
def member_app():
    members = query("SELECT member_id, CONCAT(first_name, ' ', last_name) AS name, status FROM Members "
                    "WHERE status IN ('ACTIVE','SUSPENDED') ORDER BY first_name")
    zones = query("SELECT zone_id, zone_name, district, latitude, longitude, capacity FROM ParkingZones ORDER BY zone_name")
    return render_template("member_app.html", members=members, zones=zones,
                           default_start=_default_start().strftime("%Y-%m-%dT%H:%M"))


# ---------------------------------------------------------------------------
# Lab: error codes, concurrency, scheduled jobs, clock
# ---------------------------------------------------------------------------
LAB_ERRORS = {
    "1062": "Register a member with an e-mail that already exists",
    "1451": "Delete a parking zone that vehicles still belong to",
    "1452": "Add a vehicle whose home zone id does not exist",
    "3819": "Insert a 30-minute booking (CHECK chk_book_duration, BR-03)",
    "1644": "Move a COMPLETED booking back to CANCELLED (trigger, BR-14)",
}


@pages.get("/lab")
def lab():
    members = query("SELECT m.member_id, CONCAT(m.first_name, ' ', m.last_name) AS name FROM Members m "
                    "WHERE m.status = 'ACTIVE' AND NOT EXISTS (SELECT 1 FROM Bookings b WHERE b.member_id = m.member_id "
                    "AND b.status IN ('CONFIRMED','ACTIVE')) ORDER BY m.first_name")
    vehicles = query("SELECT v.vehicle_id, v.plate_no, CONCAT(v.brand, ' ', v.model) AS car FROM Vehicles v "
                     "WHERE v.status = 'AVAILABLE' ORDER BY v.plate_no")
    start = clock.to_local(clock.now()) + dt.timedelta(days=2)
    return render_template("lab.html", errors=LAB_ERRORS, members=members, vehicles=vehicles,
                           race_start=start.replace(hour=10, minute=0, second=0).strftime("%Y-%m-%dT%H:%M"))


@pages.post("/lab/error/<code>")
def lab_error(code):
    """Run one statement that must fail, and show the raw and the friendly message."""
    sql, args = None, None
    if code == "1062":
        m = query_one("SELECT email FROM Members ORDER BY member_id LIMIT 1")
        if m:
            sql = ("INSERT INTO Members (first_name, last_name, email, phone, birth_date, license_no, "
                   "license_issue_date) VALUES ('Lab', 'Test', %s, '+900000000000', '1990-01-01', 'LAB-0001', '2010-01-01')")
            args = (m["email"],)
    elif code == "1451":
        z = query_one("SELECT home_zone_id AS id FROM Vehicles LIMIT 1")
        if z:
            sql, args = "DELETE FROM ParkingZones WHERE zone_id = %s", (z["id"],)
    elif code == "1452":
        sql = ("INSERT INTO Vehicles (home_zone_id, current_zone_id, plate_no, vin, brand, model, model_year, "
               "fuel_type, seat_count, hourly_rate) VALUES (999999, 999999, '34 LAB 999', 'LABVIN00000000001', "
               "'Lab', 'Car', 2022, 'HYBRID', 5, 200)")
    elif code == "3819":
        b = query_one("SELECT member_id FROM Members LIMIT 1")
        v = query_one("SELECT vehicle_id FROM Vehicles LIMIT 1")
        if b and v:
            sql = ("INSERT INTO Bookings (member_id, vehicle_id, start_time, end_time, booked_hourly_rate) "
                   "VALUES (%s, %s, '2027-01-10 10:00:00', '2027-01-10 10:30:00', 200)")
            args = (b["member_id"], v["vehicle_id"])
    elif code == "1644":
        b = query_one("SELECT booking_id FROM Bookings WHERE status = 'COMPLETED' LIMIT 1")
        if b:
            sql, args = "UPDATE Bookings SET status = 'CANCELLED' WHERE booking_id = %s", (b["booking_id"],)
    else:
        abort(404)
    if sql is None:
        flash({"text": "This demo needs some data first (run the seed script)."}, "error")
        return redirect(url_for("pages.lab"))
    try:
        execute(sql, args)
        flash({"text": f"Unexpected: the statement for {code} succeeded."}, "error")
    except pymysql.err.MySQLError as e:
        err = translate(e)
        flash({"text": err.message, "rule": err.rule, "code": err.mysql_code, "raw": err.mysql_message,
               "status": err.status, "lab": code}, "error")
    return redirect(url_for("pages.lab") + "#errors")


@pages.post("/lab/race")
def lab_race():
    f = request.form
    start = clock.parse_local(f.get("start_time"))
    end = start + dt.timedelta(hours=2)
    r = services.race_demo(int(f["vehicle_id"]), int(f["member_a"]), int(f["member_b"]), start, end,
                           locking=f.get("mode") != "unsafe")
    members = query("SELECT m.member_id, CONCAT(m.first_name, ' ', m.last_name) AS name FROM Members m "
                    "WHERE m.status = 'ACTIVE' AND NOT EXISTS (SELECT 1 FROM Bookings b WHERE b.member_id = m.member_id "
                    "AND b.status IN ('CONFIRMED','ACTIVE')) ORDER BY m.first_name")
    vehicles = query("SELECT v.vehicle_id, v.plate_no, CONCAT(v.brand, ' ', v.model) AS car FROM Vehicles v "
                     "WHERE v.status = 'AVAILABLE' ORDER BY v.plate_no")
    return render_template("lab.html", errors=LAB_ERRORS, members=members, vehicles=vehicles, race=r,
                           race_start=f.get("start_time"), race_form=f)


@pages.post("/lab/jobs")
def lab_jobs():
    r = services.run_scheduled_jobs()
    flash({"text": f"Scheduled jobs ran: {len(r['no_shows'])} no-show(s), {len(r['suspended'])} suspension(s).",
           "rule": "BR-07, BR-13"}, "ok")
    return redirect(request.referrer or url_for("pages.lab"))


@pages.post("/clock")
def set_clock():
    if request.form.get("reset"):
        clock.reset()
    else:
        clock.advance(int(request.form.get("minutes", 0)))
    return redirect(request.referrer or "/")


@pages.post("/sql-log/clear")
def clear_sql_log():
    SQL_LOG.clear()
    return redirect(request.referrer or "/")
