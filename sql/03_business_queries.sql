-- =====================================================================
-- ShareWheel · 03_business_queries.sql
-- Owner: AID (akif-nrl). Run after 01_schema_ddl.sql and 02_data_seed.sql.
--
-- Part A: 7 analytics queries (joins, aggregates, window functions, CTEs,
--         one recursive CTE). Each starts with the business question.
-- Part B: the double-booking transaction with SELECT ... FOR UPDATE
--         (A1 §3.4, Lab 2 Listing 1), runnable in one tab or as a live
--         two-tab demo. The script cleans up after itself, so it can be
--         run again.
-- All stored times are UTC; money is TRY.
-- =====================================================================

SET time_zone = '+00:00';
USE sharewheel;

-- ---------------------------------------------------------------------
-- Q1. Monthly revenue by stream, with a running total and the change
--     against the previous month.
-- Business question: How much money did we actually collect each month,
-- how much came from trip fees versus penalties, and is it growing?
-- Techniques: recursive CTE (month calendar), LEFT JOIN, GROUP BY,
--             SUM() OVER (running total), LAG()
-- ---------------------------------------------------------------------
WITH RECURSIVE months AS (
  SELECT DATE('2026-09-01') AS month_start
  UNION ALL
  SELECT month_start + INTERVAL 1 MONTH FROM months
   WHERE month_start < DATE('2026-12-01')
),
collected AS (
  SELECT DATE_FORMAT(p.paid_at, '%Y-%m-01')                          AS month_start,
         SUM(CASE WHEN p.trip_id    IS NOT NULL THEN p.amount ELSE 0 END) AS trip_revenue,
         SUM(CASE WHEN p.penalty_id IS NOT NULL THEN p.amount ELSE 0 END) AS penalty_revenue
    FROM Payments p
   WHERE p.status = 'SUCCEEDED'
   GROUP BY DATE_FORMAT(p.paid_at, '%Y-%m-01')
)
SELECT DATE_FORMAT(m.month_start, '%Y-%m')                              AS month,
       COALESCE(c.trip_revenue, 0)                                       AS trip_revenue,
       COALESCE(c.penalty_revenue, 0)                                    AS penalty_revenue,
       COALESCE(c.trip_revenue, 0) + COALESCE(c.penalty_revenue, 0)      AS total_revenue,
       SUM(COALESCE(c.trip_revenue, 0) + COALESCE(c.penalty_revenue, 0))
         OVER (ORDER BY m.month_start)                                   AS running_total,
       ROUND(100 * ( (COALESCE(c.trip_revenue, 0) + COALESCE(c.penalty_revenue, 0))
                   / NULLIF(LAG(COALESCE(c.trip_revenue, 0) + COALESCE(c.penalty_revenue, 0))
                              OVER (ORDER BY m.month_start), 0) - 1), 1) AS change_vs_prev_pct
  FROM months m
  LEFT JOIN collected c ON c.month_start = m.month_start
 ORDER BY m.month_start;

-- ---------------------------------------------------------------------
-- Q2. Fleet utilisation per vehicle, ranked inside each fuel type.
-- Business question: Which cars earn their parking space, and which
-- ones sit idle and could be moved to a busier zone?
-- Techniques: CTE, JOIN (3 tables), GROUP BY, RANK() OVER (PARTITION BY)
-- Utilisation = booked hours of COMPLETED/ACTIVE bookings divided by the
-- hours between 1 Sep 2026 and 12 Dec 2026 (2448 h).
-- ---------------------------------------------------------------------
WITH usage_per_vehicle AS (
  SELECT v.vehicle_id,
         v.plate_no,
         CONCAT(v.brand, ' ', v.model)                                   AS car,
         v.fuel_type,
         v.status,
         hz.zone_name                                                    AS home_zone,
         COUNT(b.booking_id)                                             AS trips,
         COALESCE(SUM(TIMESTAMPDIFF(MINUTE, b.start_time, b.end_time)), 0) / 60 AS booked_hours,
         COALESCE(SUM(f.trip_fee), 0)                                    AS fee_revenue
    FROM Vehicles v
    JOIN ParkingZones hz ON hz.zone_id = v.home_zone_id
    LEFT JOIN Bookings b ON b.vehicle_id = v.vehicle_id
                        AND b.status IN ('COMPLETED','ACTIVE')
    LEFT JOIN v_trip_fees f ON f.booking_id = b.booking_id
   GROUP BY v.vehicle_id, v.plate_no, car, v.fuel_type, v.status, hz.zone_name
)
SELECT vehicle_id, plate_no, car, fuel_type, status, home_zone, trips,
       ROUND(booked_hours, 1)                                            AS booked_hours,
       ROUND(100 * booked_hours / 2448, 1)                               AS utilisation_pct,
       fee_revenue,
       RANK() OVER (PARTITION BY fuel_type ORDER BY fee_revenue DESC)    AS rank_in_fuel_type
  FROM usage_per_vehicle
 ORDER BY fuel_type, rank_in_fuel_type;

-- ---------------------------------------------------------------------
-- Q3. Top 10 members by money paid, with their share of all revenue.
-- Business question: Who are our most valuable members, and how much of
-- our income depends on them (candidates for a loyalty offer)?
-- Techniques: CTE, UNION ALL of the two payment paths (trip -> booking
-- and penalty -> booking), GROUP BY, DENSE_RANK(), SUM() OVER ()
-- ---------------------------------------------------------------------
WITH member_payments AS (
  SELECT b.member_id, p.amount, 'TRIP' AS kind
    FROM Payments p
    JOIN Trips t    ON t.trip_id = p.trip_id
    JOIN Bookings b ON b.booking_id = t.booking_id
   WHERE p.status = 'SUCCEEDED'
  UNION ALL
  SELECT b.member_id, p.amount, 'PENALTY'
    FROM Payments p
    JOIN Penalties pe ON pe.penalty_id = p.penalty_id
    JOIN Bookings b   ON b.booking_id = pe.booking_id
   WHERE p.status = 'SUCCEEDED'
),
per_member AS (
  SELECT member_id,
         SUM(amount)                                       AS total_paid,
         SUM(CASE WHEN kind = 'TRIP' THEN amount ELSE 0 END) AS trip_fees,
         SUM(CASE WHEN kind = 'PENALTY' THEN amount ELSE 0 END) AS penalties_paid
    FROM member_payments
   GROUP BY member_id
),
ranked AS (
  SELECT pm.*,
         DENSE_RANK() OVER (ORDER BY total_paid DESC)               AS spend_rank,
         ROUND(100 * total_paid / SUM(total_paid) OVER (), 2)       AS share_of_revenue_pct
    FROM per_member pm
)
SELECT r.spend_rank, m.member_id, CONCAT(m.first_name, ' ', m.last_name) AS member,
       m.status, r.trip_fees, r.penalties_paid, r.total_paid, r.share_of_revenue_pct
  FROM ranked r
  JOIN Members m ON m.member_id = r.member_id
 WHERE r.spend_rank <= 10
 ORDER BY r.spend_rank, m.member_id;

-- ---------------------------------------------------------------------
-- Q4. Penalty profile: how often each rule is broken and how much of it
--     is still unpaid.
-- Business question: Which business rule (BR-06, BR-07, BR-09, BR-10,
-- BR-11) causes the most penalties, and how much money is outstanding?
-- Techniques: JOIN to a Conger view (paid status is derived, not stored),
-- GROUP BY with conditional aggregates, share of total via SUM() OVER ()
-- ---------------------------------------------------------------------
SELECT ps.penalty_type,
       COUNT(*)                                                         AS penalties,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)                 AS share_pct,
       SUM(ps.amount)                                                   AS issued_total,
       SUM(CASE WHEN ps.is_paid = 1 THEN ps.amount ELSE 0 END)          AS collected,
       SUM(CASE WHEN ps.is_paid = 0 THEN ps.amount ELSE 0 END)          AS outstanding,
       ROUND(AVG(ps.amount), 2)                                         AS avg_amount,
       COUNT(DISTINCT ps.member_id)                                     AS members_affected
  FROM v_penalty_status ps
 GROUP BY ps.penalty_type
 ORDER BY penalties DESC;

-- ---------------------------------------------------------------------
-- Q5. BR-13 watch list: members with unpaid penalties, how close they
--     are to automatic suspension.
-- Business question: Which members should support contact today, before
-- the nightly job suspends them (3+ unpaid penalties, or one unpaid for
-- more than 30 days)?
-- Techniques: CTE over a view, GROUP BY, CASE, ROW_NUMBER() to show each
-- member's oldest unpaid penalty
-- ---------------------------------------------------------------------
WITH unpaid AS (
  SELECT ps.member_id, ps.penalty_id, ps.penalty_type, ps.amount, ps.issued_at,
         DATEDIFF(UTC_DATE(), DATE(ps.issued_at))                       AS days_open,
         ROW_NUMBER() OVER (PARTITION BY ps.member_id ORDER BY ps.issued_at) AS age_order
    FROM v_penalty_status ps
   WHERE ps.is_paid = 0
),
per_member AS (
  SELECT member_id,
         COUNT(*)        AS unpaid_count,
         SUM(amount)     AS unpaid_total,
         MAX(days_open)  AS oldest_days
    FROM unpaid
   GROUP BY member_id
)
SELECT m.member_id,
       CONCAT(m.first_name, ' ', m.last_name)                           AS member,
       m.status,
       pm.unpaid_count, pm.unpaid_total, pm.oldest_days,
       u.penalty_type                                                   AS oldest_unpaid_type,
       CASE
         WHEN m.status = 'SUSPENDED'                          THEN 'Already suspended'
         WHEN pm.unpaid_count >= 3 OR pm.oldest_days > 30    THEN 'Suspended at next job run'
         WHEN pm.unpaid_count = 2 OR pm.oldest_days > 20     THEN 'Contact now'
         ELSE 'Monitor'
       END                                                              AS br13_action,
       30 - pm.oldest_days                                              AS days_until_30_day_rule
  FROM per_member pm
  JOIN Members m ON m.member_id = pm.member_id
  JOIN unpaid u  ON u.member_id = pm.member_id AND u.age_order = 1
 ORDER BY (m.status = 'SUSPENDED') DESC, pm.unpaid_count DESC, pm.oldest_days DESC;

-- ---------------------------------------------------------------------
-- Q6. Idle time between bookings and punctuality per zone.
-- Business question: In which zones do cars wait longest between
-- trips, and where are late returns most common (so the next member
-- is affected)?
-- Techniques: LAG() OVER (PARTITION BY vehicle), CTE, JOIN, GROUP BY,
-- HAVING
-- ---------------------------------------------------------------------
WITH trip_seq AS (
  SELECT b.vehicle_id,
         v.home_zone_id,
         t.actual_start,
         t.actual_end,
         b.end_time,
         LAG(t.actual_end) OVER (PARTITION BY b.vehicle_id ORDER BY t.actual_start) AS prev_trip_end
    FROM Trips t
    JOIN Bookings b ON b.booking_id = t.booking_id
    JOIN Vehicles v ON v.vehicle_id = b.vehicle_id
   WHERE t.actual_end IS NOT NULL
)
SELECT z.zone_name,
       COUNT(*)                                                         AS finished_trips,
       ROUND(AVG(TIMESTAMPDIFF(MINUTE, ts.prev_trip_end, ts.actual_start)) / 1440, 1)
                                                                        AS avg_idle_days,
       SUM(ts.actual_end > ts.end_time)                                 AS late_returns,
       ROUND(100 * AVG(ts.actual_end > ts.end_time), 1)                 AS late_return_pct
  FROM trip_seq ts
  JOIN ParkingZones z ON z.zone_id = ts.home_zone_id
 GROUP BY z.zone_id, z.zone_name
HAVING COUNT(*) >= 3
 ORDER BY avg_idle_days DESC;

-- ---------------------------------------------------------------------
-- Q7. Damage history per vehicle with repair time.
-- Business question: Which cars are damaged most often, how long does a
-- repair take, and are any cars still waiting for a technician (BR-12)?
-- Techniques: LEFT JOIN (4 tables), GROUP BY, conditional aggregates,
-- window AVG() OVER () for the fleet-wide average repair time
-- ---------------------------------------------------------------------
SELECT v.vehicle_id,
       v.plate_no,
       CONCAT(v.brand, ' ', v.model)                                    AS car,
       v.status,
       COUNT(d.report_id)                                               AS reports,
       SUM(d.severity IN ('MODERATE','SEVERE'))                         AS serious_reports,
       SUM(d.resolved_at IS NULL)                                       AS open_reports,
       SUM(d.trip_id IS NOT NULL)                                       AS linked_to_a_trip,
       ROUND(AVG(TIMESTAMPDIFF(HOUR, d.reported_at, d.resolved_at)), 1) AS avg_repair_hours,
       ROUND(AVG(AVG(TIMESTAMPDIFF(HOUR, d.reported_at, d.resolved_at))) OVER (), 1)
                                                                        AS fleet_avg_repair_hours,
       GROUP_CONCAT(DISTINCT s.full_name ORDER BY s.full_name SEPARATOR ', ') AS technicians
  FROM Vehicles v
  JOIN DamageReports d ON d.vehicle_id = v.vehicle_id
  LEFT JOIN Staff s    ON s.staff_id = d.staff_id AND s.staff_role = 'TECHNICIAN'
 GROUP BY v.vehicle_id, v.plate_no, car, v.status
 ORDER BY open_reports DESC, reports DESC, v.vehicle_id;


-- =====================================================================
-- Part B. Double booking prevented with SELECT ... FOR UPDATE (BR-02)
-- =====================================================================
-- Scenario: members 7 and 8 both try to book vehicle 5 for
-- 28 Dec 2026 10:00-12:00 UTC at the same moment. Both are ACTIVE and
-- have no other open booking; the car is AVAILABLE and free then.
--
-- Live demo with two tabs (Workbench: File > New Query Tab):
--   Tab A: run the SESSION A block up to and including the INSERT,
--          but NOT the COMMIT yet.
--   Tab B: run the SESSION B block. It stops at the Vehicles
--          SELECT ... FOR UPDATE and waits for tab A's lock.
--   Tab A: run COMMIT.
--   Tab B: continues, sees 1 overlapping booking, inserts nothing and
--          rolls back. Without FOR UPDATE both tabs would insert.
-- Run as one script, the blocks simply run one after the other and give
-- the same result.
--
-- Why it works: the conflicting booking does not exist yet, so there is
-- no Bookings row to lock (phantom problem). Locking the parent Vehicles
-- row turns every booking attempt for that car into a queue. Locks are
-- taken in the order Members -> Vehicles, as in the app, to reduce the
-- risk of deadlocks (on error 1213/1205 the app retries up to 3 times).
-- READ COMMITTED makes the COUNT(*) after the wait see the new row.
-- ---------------------------------------------------------------------

-- ===== SESSION A (member 7) =====
SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;
SET @member := 7, @vehicle := 5,
    @start  := '2026-12-28 10:00:00', @end := '2026-12-28 12:00:00';
START TRANSACTION;
SELECT status FROM Members WHERE member_id = @member FOR UPDATE INTO @member_status;
SELECT status, hourly_rate FROM Vehicles
 WHERE vehicle_id = @vehicle FOR UPDATE INTO @vehicle_status, @rate;   -- the lock
SELECT COUNT(*) INTO @open_bookings FROM Bookings                  -- BR-04
 WHERE member_id = @member AND status IN ('CONFIRMED','ACTIVE');
SELECT COUNT(*) INTO @overlaps FROM Bookings                       -- BR-02
 WHERE vehicle_id = @vehicle AND status IN ('CONFIRMED','ACTIVE')
   AND start_time < @end AND end_time > @start;
INSERT INTO Bookings (member_id, vehicle_id, start_time, end_time, booked_hourly_rate, status)
SELECT @member, @vehicle, @start, @end, @rate, 'CONFIRMED'
  FROM DUAL
 WHERE @member_status = 'ACTIVE' AND @vehicle_status = 'AVAILABLE'
   AND @open_bookings = 0 AND @overlaps = 0;
SELECT 'Session A (member 7)' AS session, @overlaps AS overlaps_seen,
       ROW_COUNT() AS rows_inserted;
COMMIT;

-- ===== SESSION B (member 8) =====
SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;
SET @member := 8, @vehicle := 5,
    @start  := '2026-12-28 10:00:00', @end := '2026-12-28 12:00:00';
START TRANSACTION;
SELECT status FROM Members WHERE member_id = @member FOR UPDATE INTO @member_status;
SELECT status, hourly_rate FROM Vehicles
 WHERE vehicle_id = @vehicle FOR UPDATE INTO @vehicle_status, @rate;   -- waits for A in the live demo
SELECT COUNT(*) INTO @open_bookings FROM Bookings
 WHERE member_id = @member AND status IN ('CONFIRMED','ACTIVE');
SELECT COUNT(*) INTO @overlaps FROM Bookings
 WHERE vehicle_id = @vehicle AND status IN ('CONFIRMED','ACTIVE')
   AND start_time < @end AND end_time > @start;
INSERT INTO Bookings (member_id, vehicle_id, start_time, end_time, booked_hourly_rate, status)
SELECT @member, @vehicle, @start, @end, @rate, 'CONFIRMED'
  FROM DUAL
 WHERE @member_status = 'ACTIVE' AND @vehicle_status = 'AVAILABLE'
   AND @open_bookings = 0 AND @overlaps = 0;
SELECT 'Session B (member 8)' AS session, @overlaps AS overlaps_seen,
       ROW_COUNT() AS rows_inserted;                                -- 0: the app returns 409
ROLLBACK;                                                           -- releases the locks

-- Result: exactly one booking for vehicle 5 in that slot
SELECT booking_id, member_id, vehicle_id, start_time, end_time, booked_hourly_rate, status
  FROM Bookings
 WHERE vehicle_id = 5 AND start_time = '2026-12-28 10:00:00';

-- Clean-up so the demo can be repeated (the demo booking has no trip,
-- penalty or payment, so the RESTRICT foreign keys allow the delete)
DELETE FROM Bookings
 WHERE vehicle_id = 5 AND start_time = '2026-12-28 10:00:00'
   AND member_id IN (7, 8) AND status = 'CONFIRMED';
SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ;           -- MySQL default
