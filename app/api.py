"""JSON REST API: the endpoints of Assignment 1 §2.1 under /api.

Authentication (JWT) is out of scope for the course demo, so the member or
staff id is passed in the request instead of being read from a token.
"""

from flask import Blueprint, jsonify, request

import clock
import services
from db import SQL_LOG, ApiError

api = Blueprint("api", __name__, url_prefix="/api")


def body():
    return request.get_json(silent=True) or {}


def window():
    try:
        return clock.parse_iso_utc(request.args.get("from")), clock.parse_iso_utc(request.args.get("to"))
    except ValueError:
        raise ApiError(422, "from/to must be ISO timestamps, e.g. 2026-12-14T09:00:00Z")


@api.post("/auth/register")
def register():
    return jsonify(services.register_member(body())), 201


@api.patch("/members/<int:member_id>/activate")
def activate(member_id):
    return jsonify(services.activate_member(member_id))


@api.get("/zones")
def zones():
    from db import query
    return jsonify(query("SELECT z.*, o.parked_vehicles, o.occupancy_pct FROM ParkingZones z "
                         "JOIN v_zone_occupancy o ON o.zone_id = z.zone_id ORDER BY z.zone_name"))


@api.get("/zones/<int:zone_id>/vehicles")
def zone_vehicles(zone_id):
    start, end = window()
    return jsonify(services.free_vehicles(zone_id, start, end))


@api.post("/bookings")
def create_booking():
    d = body()
    try:
        start, end = clock.parse_iso_utc(d.get("start_time")), clock.parse_iso_utc(d.get("end_time"))
    except ValueError:
        raise ApiError(422, "start_time/end_time must be ISO timestamps.")
    return jsonify(services.create_booking(d.get("member_id"), d.get("vehicle_id"), start, end)), 201


@api.delete("/bookings/<int:booking_id>")
def cancel_booking(booking_id):
    return jsonify(services.cancel_booking(booking_id))


@api.post("/bookings/<int:booking_id>/trip")
def start_trip(booking_id):
    d = body()
    r = services.start_trip(booking_id, d.get("start_km"), d.get("start_fuel_pct"))
    return jsonify(r), (200 if r["already_started"] else 201)


@api.patch("/trips/<int:trip_id>/end")
def end_trip(trip_id):
    d = body()
    return jsonify(services.end_trip(trip_id, d.get("end_km"), d.get("end_fuel_pct"), d.get("return_zone_id")))


@api.post("/payments")
def pay():
    d = body()
    r = services.pay(d.get("trip_id"), d.get("penalty_id"), d.get("method", "CARD"),
                     d.get("idempotency_key"), bool(d.get("simulate_failure")))
    return jsonify(r), (200 if r.get("replayed") else 201)


@api.get("/members/<int:member_id>/penalties")
def member_penalties(member_id):
    return jsonify(services.member_penalties(member_id))


@api.get("/members/<int:member_id>/bookings")
def member_bookings(member_id):
    from db import query
    return jsonify(query(
        "SELECT b.*, v.plate_no, v.brand, v.model, v.home_zone_id, t.trip_id, t.actual_start, t.actual_end, "
        "       f.trip_fee, f.is_paid "
        "FROM Bookings b JOIN Vehicles v ON v.vehicle_id = b.vehicle_id "
        "LEFT JOIN Trips t ON t.booking_id = b.booking_id "
        "LEFT JOIN v_trip_fees f ON f.trip_id = t.trip_id "
        "WHERE b.member_id = %s ORDER BY b.start_time DESC LIMIT 20", (member_id,)))


@api.post("/vehicles/<int:vehicle_id>/damage-reports")
def report_damage(vehicle_id):
    d = body()
    return jsonify(services.report_damage(vehicle_id, d.get("severity"), d.get("description"),
                                          d.get("trip_id"), d.get("staff_id"))), 201


@api.patch("/damage-reports/<int:report_id>/resolve")
def resolve_damage(report_id):
    return jsonify(services.resolve_damage(report_id, body().get("staff_id")))


@api.patch("/vehicles/<int:vehicle_id>/relocate")
def relocate(vehicle_id):
    return jsonify(services.relocate_vehicle(vehicle_id, body().get("zone_id")))


@api.get("/admin/fleet-status")
def fleet_status():
    return jsonify(services.fleet_status())


@api.post("/admin/jobs/run")
def run_jobs():
    return jsonify(services.run_scheduled_jobs())


# --- demo helpers -----------------------------------------------------------
@api.get("/clock")
def get_clock():
    return jsonify({"now_utc": clock.now(), "now_local": clock.to_local(clock.now()),
                    "offset_minutes": clock.offset_minutes()})


@api.post("/clock")
def set_clock():
    d = body()
    if d.get("reset"):
        clock.reset()
    else:
        clock.advance(int(d.get("minutes", 0)))
    return get_clock()


@api.get("/sql-log")
def sql_log():
    since = float(request.args.get("since", 0))
    return jsonify([e for e in list(SQL_LOG) if e["t"] > since])
