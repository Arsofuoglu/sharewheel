"""Database access: one connection per request, a logging cursor that feeds
the SQL panel, a transaction helper, and translation of MySQL error codes
into messages a user can act on."""

import os
import re
import threading
import time
from collections import deque
from contextlib import contextmanager

import pymysql
from dotenv import load_dotenv
from flask import g, has_request_context, request

# .env lives in the repository root (one level above /app); it is git-ignored.
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))


# ---------------------------------------------------------------------------
# SQL log (shown in the SQL panel of every page)
# ---------------------------------------------------------------------------
SQL_LOG = deque(maxlen=120)
_log_lock = threading.Lock()
_req_counter = iter(range(1, 10**9))


def _kind(sql):
    head = sql.lstrip().split(None, 1)[0].upper() if sql.strip() else ""
    if head == "SELECT":
        return "lock" if "FOR UPDATE" in sql.upper() else "read"
    if head in ("INSERT", "UPDATE", "DELETE"):
        return head.lower()
    return "tx"  # START TRANSACTION, COMMIT, ROLLBACK, SET ...


def _request_label():
    if not has_request_context():
        return getattr(threading.current_thread(), "sql_label", "background")
    if "req_label" not in g:
        g.req_label = f"#{next(_req_counter)} {request.method} {request.path}"
    return g.req_label


def log_entry(sql, kind=None, rows=None, ms=None, error=None):
    if sql.startswith("SET time_zone"):     # connection setup, not part of the request
        return
    entry = {
        "req": _request_label(),
        "sql": sql.strip(),
        "kind": kind or _kind(sql),
        "rows": rows,
        "ms": ms,
        "error": error,
        "t": time.time(),
    }
    with _log_lock:
        SQL_LOG.append(entry)


def note(text):
    """Log something the database did on its own, e.g. a trigger firing."""
    log_entry(text, kind="trigger")


class LoggingCursor(pymysql.cursors.DictCursor):
    def execute(self, query, args=None):
        sql = self.mogrify(query, args)
        t0 = time.perf_counter()
        try:
            n = super().execute(query, args)
        except pymysql.err.MySQLError as e:
            log_entry(sql, error=f"{e.args[0]}: {e.args[1] if len(e.args) > 1 else ''}",
                      ms=round((time.perf_counter() - t0) * 1000, 1))
            raise
        log_entry(sql, rows=n, ms=round((time.perf_counter() - t0) * 1000, 1))
        return n


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------
def connect():
    return pymysql.connect(
        host=os.environ.get("DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.environ.get("DB_NAME", "sharewheel"),
        charset="utf8mb4",
        cursorclass=LoggingCursor,
        autocommit=True,
        # All DATETIME values are UTC (A1 EC-6); make NOW()/CURRENT_TIMESTAMP UTC too.
        init_command="SET time_zone = '+00:00'",
    )


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, args=None, conn=None):
    with (conn or get_db()).cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def query_one(sql, args=None, conn=None):
    rows = query(sql, args, conn)
    return rows[0] if rows else None


def execute(sql, args=None, conn=None):
    """Single auto-committed statement; returns lastrowid (or rowcount)."""
    with (conn or get_db()).cursor() as cur:
        n = cur.execute(sql, args)
        return cur.lastrowid or n


@contextmanager
def transaction(conn=None, isolation=None):
    """START TRANSACTION ... COMMIT, or ROLLBACK if anything inside raises."""
    conn = conn or get_db()
    cur = conn.cursor()
    if isolation:
        cur.execute(f"SET TRANSACTION ISOLATION LEVEL {isolation}")
    cur.execute("START TRANSACTION")
    try:
        yield cur
    except BaseException:
        try:
            cur.execute("ROLLBACK")
        except pymysql.err.MySQLError:
            pass
        raise
    else:
        cur.execute("COMMIT")
    finally:
        cur.close()


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class ApiError(Exception):
    """An expected failure with an HTTP status and a message for the user."""

    def __init__(self, status, message, rule=None, mysql_code=None, mysql_message=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.rule = rule
        self.mysql_code = mysql_code
        self.mysql_message = mysql_message

    def to_dict(self):
        d = {"error": self.message, "status": self.status}
        if self.rule:
            d["rule"] = self.rule
        if self.mysql_code:
            d["mysql_code"] = self.mysql_code
            d["mysql_message"] = self.mysql_message
        return d


UNIQUE_MESSAGES = {
    "uq_member_email": "This e-mail address is already registered.",
    "uq_member_phone": "This phone number is already registered.",
    "uq_member_license": "This driving licence number is already registered.",
    "uq_zone_name": "A parking zone with this name already exists.",
    "uq_vehicle_plate": "A vehicle with this plate number already exists.",
    "uq_vehicle_vin": "A vehicle with this VIN already exists.",
    "uq_staff_email": "A staff member with this e-mail address already exists.",
    "uq_trip_booking": "This booking already has a trip.",
    "uq_penalty_booking_type": "This booking already has a penalty of this type.",
    "uq_payment_idempotency": "This payment request was already received.",
    "uq_payment_provider_txn": "This provider transaction is already recorded.",
    "uq_payment_trip_once": "This trip is already paid.",
    "uq_payment_penalty_once": "This penalty is already paid.",
}

# 1451: a parent row cannot be deleted because child rows point to it.
PARENT_MESSAGES = {
    "fk_book_member": "This member has bookings, so the row cannot be deleted. Close the account instead.",
    "fk_book_vehicle": "This vehicle has bookings, so the row cannot be deleted. Retire the vehicle instead.",
    "fk_vehicle_home_zone": "Vehicles have this zone as their home zone. Reassign them first.",
    "fk_vehicle_current_zone": "Vehicles are parked in this zone. Move them first.",
    "fk_trip_return_zone": "Trips ended in this zone, so it is part of the trip history.",
    "fk_trip_booking": "This booking has a trip.",
    "fk_penalty_booking": "This booking has penalties.",
    "fk_damage_vehicle": "This vehicle has damage reports.",
    "fk_damage_trip": "This trip has damage reports.",
    "fk_damage_staff": "This staff member is linked to damage reports. Deactivate them instead.",
    "fk_payment_trip": "This trip has payments.",
    "fk_payment_penalty": "This penalty has payments.",
}

# 1452: a child row points to a parent that does not exist.
CHILD_MESSAGES = {
    "fk_book_member": "The selected member does not exist.",
    "fk_book_vehicle": "The selected vehicle does not exist.",
    "fk_vehicle_home_zone": "The selected home zone does not exist.",
    "fk_vehicle_current_zone": "The selected current zone does not exist.",
    "fk_trip_return_zone": "The selected return zone does not exist.",
    "fk_trip_booking": "The booking does not exist.",
    "fk_penalty_booking": "The booking does not exist.",
    "fk_damage_vehicle": "The vehicle does not exist.",
    "fk_damage_trip": "The trip does not exist.",
    "fk_damage_staff": "The staff member does not exist.",
    "fk_payment_trip": "The trip does not exist.",
    "fk_payment_penalty": "The penalty does not exist.",
}

CHECK_MESSAGES = {
    "chk_member_license_after_birth": ("The licence issue date must be after the birth date.", "BR-01"),
    "chk_member_activation_eligible": ("At activation, the member must be 21 or older and have held a licence for at least 2 years.", "BR-01"),
    "chk_member_activation_required": ("Active and suspended members need an activation time.", "BR-01"),
    "chk_zone_lat": ("Latitude must be between -90 and 90.", None),
    "chk_zone_lon": ("Longitude must be between -180 and 180.", None),
    "chk_zone_capacity": ("Capacity must be greater than 0.", None),
    "chk_vehicle_year": ("Model year must be 2015 or later.", None),
    "chk_vehicle_seats": ("Seat count must be between 2 and 9.", None),
    "chk_vehicle_rate": ("Hourly rate must be greater than 0.", None),
    "chk_book_duration": ("A booking must last at least 1 hour and at most 72 hours.", "BR-03"),
    "chk_book_rate": ("The booked rate must be greater than 0.", None),
    "chk_book_cancel": ("A cancelled booking needs a cancellation time and reason. Other bookings cannot have either.", "BR-06"),
    "chk_trip_end_after_start": ("A trip must end after it started.", None),
    "chk_trip_km": ("The end odometer reading cannot be lower than the start reading.", None),
    "chk_trip_start_fuel": ("Fuel level must be between 0 and 100.", None),
    "chk_trip_end_fuel": ("Fuel level must be between 0 and 100.", None),
    "chk_trip_end_together": ("End time, km, fuel and return zone must be recorded together.", None),
    "chk_penalty_amount": ("A penalty amount must be greater than 0.", None),
    "chk_damage_resolved_after": ("A report must be resolved after it was reported.", "BR-12"),
    "chk_damage_reporter_known": ("A damage report needs a trip or a staff member.", "BR-12"),
    "chk_damage_resolver_known": ("A resolved report needs the technician who resolved it.", "BR-12"),
    "chk_payment_one_target": ("A payment must be for exactly one trip or one penalty.", None),
    "chk_payment_amount": ("A payment amount must be greater than 0.", None),
    "chk_payment_paid_at": ("Only succeeded or refunded payments have a paid time.", None),
}

_constraint_re = re.compile(r"CONSTRAINT `(\w+)`")
_key_re = re.compile(r"for key '(?:[\w]+\.)?(\w+)'")
_check_re = re.compile(r"Check constraint '(\w+)'")
_column_re = re.compile(r"[Cc]olumn '(\w+)'")


def translate(e):
    """Turn a pymysql error into an ApiError with a user-facing message."""
    code = e.args[0] if e.args else None
    msg = e.args[1] if len(e.args) > 1 else str(e)

    def err(status, text, rule=None):
        return ApiError(status, text, rule=rule, mysql_code=code, mysql_message=msg)

    if code == 1062:
        m = _key_re.search(msg)
        key = m.group(1) if m else ""
        return err(409, UNIQUE_MESSAGES.get(key, "This value already exists."))
    if code == 1451:
        m = _constraint_re.search(msg)
        c = m.group(1) if m else ""
        return err(409, "Cannot delete: other records still refer to this row. "
                   + PARENT_MESSAGES.get(c, ""))
    if code == 1452:
        m = _constraint_re.search(msg)
        c = m.group(1) if m else ""
        return err(422, CHILD_MESSAGES.get(c, "A referenced record does not exist."))
    if code == 3819:
        m = _check_re.search(msg)
        text, rule = CHECK_MESSAGES.get(m.group(1) if m else "", ("A value breaks a rule of the database.", None))
        return err(422, text, rule)
    if code == 1644:  # SIGNAL from a trigger
        rule = re.search(r"BR-\d+", msg)
        return err(409, msg.split(": ", 1)[-1], rule.group(0) if rule else None)
    if code == 1048:
        m = _column_re.search(msg)
        return err(422, f"{(m.group(1) if m else 'A field').replace('_', ' ').capitalize()} is required.")
    if code in (1292, 1366, 1265):
        m = _column_re.search(msg)
        return err(422, f"Invalid value for {(m.group(1) if m else 'a field').replace('_', ' ')}.")
    if code == 1406:
        m = _column_re.search(msg)
        return err(422, f"The value for {(m.group(1) if m else 'a field').replace('_', ' ')} is too long.")
    if code in (1213, 1205):
        return err(503, "The database was busy (lock conflict). Please try again.")
    if code in (2003, 2013, 1045):
        return err(503, "Cannot reach the database. Is MySQL running and is .env correct?")
    return err(500, "Unexpected database error.")
