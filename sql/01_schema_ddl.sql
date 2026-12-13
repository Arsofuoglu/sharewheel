-- =====================================================================
-- ShareWheel · 01_schema_ddl.sql
-- Master DDL script: database, 9 tables, triggers and Conger views.
-- Target: MySQL 8.0.16+ (InnoDB, CHECK constraints enforced), utf8mb4.
--
-- Based on the revised Assignment 1 schema. Owner: DD (ahmtberk).
-- DD review: verified on MySQL 8.4.13 (9 tables, 6 triggers, 5 views).
-- Re-ran the full script and tested constraints, BR-08 billing and BR-12 damage resolution.
--
-- Run: MySQL Workbench > File > Open SQL Script > Execute (lightning icon)
--   or: mysql -u root -p < sql/01_schema_ddl.sql
-- The script is re-runnable: it drops and recreates the database.
-- Running as a non-root user with binary logging on? Creating triggers
-- then needs: SET PERSIST log_bin_trust_function_creators = 1; (as root)
-- =====================================================================

DROP DATABASE IF EXISTS sharewheel;
CREATE DATABASE sharewheel
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;
USE sharewheel;

-- ---------------------------------------------------------------------
-- FK policy (A1 §2.4): no cascades. ON DELETE RESTRICT ON UPDATE RESTRICT.
-- MySQL forbids referential actions on columns used in CHECK constraints,
-- so these five FKs have no clause (InnoDB default NO ACTION = RESTRICT):
--   Trips.return_zone_id, DamageReports.trip_id, DamageReports.staff_id,
--   Payments.trip_id, Payments.penalty_id
-- ---------------------------------------------------------------------

-- 1. Members ------------------------------------------------------------
CREATE TABLE Members (
  member_id          INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  first_name         VARCHAR(50)  NOT NULL,
  last_name          VARCHAR(50)  NOT NULL,
  email              VARCHAR(120) NOT NULL,
  phone              VARCHAR(20)  NOT NULL,
  birth_date         DATE         NOT NULL,            -- age is derived (BR-01)
  license_no         VARCHAR(20)  NOT NULL,
  license_issue_date DATE         NOT NULL,
  payment_token      VARCHAR(64)  NULL,                -- provider token, no card data
  status             ENUM('PENDING','ACTIVE','SUSPENDED','CLOSED')
                     NOT NULL DEFAULT 'PENDING',
  created_at         DATETIME     NOT NULL DEFAULT (UTC_TIMESTAMP()),
  activated_at       DATETIME     NULL,                -- first activation in UTC
  CONSTRAINT uq_member_email   UNIQUE (email),
  CONSTRAINT uq_member_phone   UNIQUE (phone),
  CONSTRAINT uq_member_license UNIQUE (license_no),
  CONSTRAINT chk_member_license_after_birth CHECK (license_issue_date > birth_date),
  CONSTRAINT chk_member_activation_eligible CHECK (
    activated_at IS NULL OR (activated_at >= birth_date + INTERVAL 21 YEAR
                            AND activated_at >= license_issue_date + INTERVAL 2 YEAR)),
  CONSTRAINT chk_member_activation_required CHECK (status IN ('PENDING','CLOSED') OR activated_at IS NOT NULL)
) ENGINE = InnoDB;

-- 2. ParkingZones -------------------------------------------------------
CREATE TABLE ParkingZones (
  zone_id    INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  zone_name  VARCHAR(80)       NOT NULL,
  district   VARCHAR(60)       NOT NULL,
  city       VARCHAR(60)       NOT NULL DEFAULT 'Istanbul',
  latitude   DECIMAL(9,6)      NOT NULL,
  longitude  DECIMAL(9,6)      NOT NULL,
  capacity   SMALLINT UNSIGNED NOT NULL,
  CONSTRAINT uq_zone_name     UNIQUE (zone_name),
  CONSTRAINT chk_zone_lat      CHECK (latitude  BETWEEN -90  AND 90),
  CONSTRAINT chk_zone_lon      CHECK (longitude BETWEEN -180 AND 180),
  CONSTRAINT chk_zone_capacity CHECK (capacity > 0)
) ENGINE = InnoDB;

-- 3. Vehicles -----------------------------------------------------------
CREATE TABLE Vehicles (
  vehicle_id      INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  home_zone_id    INT UNSIGNED NOT NULL,              -- where the car belongs (BR-11)
  current_zone_id INT UNSIGNED NOT NULL,              -- where it is parked now
  plate_no        VARCHAR(12)  NOT NULL,
  vin             CHAR(17)     NOT NULL,
  brand           VARCHAR(40)  NOT NULL,
  model           VARCHAR(40)  NOT NULL,
  model_year      SMALLINT     NOT NULL,
  fuel_type       ENUM('GASOLINE','DIESEL','HYBRID','ELECTRIC') NOT NULL,
  seat_count      TINYINT UNSIGNED NOT NULL,
  hourly_rate     DECIMAL(8,2) NOT NULL,              -- current tariff
  status          ENUM('AVAILABLE','MAINTENANCE','RETIRED')
                  NOT NULL DEFAULT 'AVAILABLE',
  CONSTRAINT uq_vehicle_plate UNIQUE (plate_no),
  CONSTRAINT uq_vehicle_vin   UNIQUE (vin),
  CONSTRAINT fk_vehicle_home_zone FOREIGN KEY (home_zone_id)
    REFERENCES ParkingZones(zone_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_vehicle_current_zone FOREIGN KEY (current_zone_id)
    REFERENCES ParkingZones(zone_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_vehicle_year  CHECK (model_year >= 2015),
  CONSTRAINT chk_vehicle_seats CHECK (seat_count BETWEEN 2 AND 9),
  CONSTRAINT chk_vehicle_rate  CHECK (hourly_rate > 0)
) ENGINE = InnoDB;

-- 4. Staff --------------------------------------------------------------
CREATE TABLE Staff (
  staff_id   INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  full_name  VARCHAR(100) NOT NULL,
  email      VARCHAR(120) NOT NULL,
  staff_role ENUM('FLEET_OPERATOR','TECHNICIAN','SUPPORT_AGENT','FINANCE_AUDITOR') NOT NULL,
  is_active  BOOLEAN      NOT NULL DEFAULT TRUE,
  CONSTRAINT uq_staff_email UNIQUE (email)
) ENGINE = InnoDB;

-- 5. Bookings (M:N junction between Members and Vehicles) ----------------
CREATE TABLE Bookings (
  booking_id         INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  member_id          INT UNSIGNED NOT NULL,
  vehicle_id         INT UNSIGNED NOT NULL,
  start_time         DATETIME     NOT NULL,           -- UTC
  end_time           DATETIME     NOT NULL,
  booked_hourly_rate DECIMAL(8,2) NOT NULL,           -- snapshot of Vehicles.hourly_rate
  status             ENUM('CONFIRMED','ACTIVE','COMPLETED','CANCELLED','NO_SHOW')
                     NOT NULL DEFAULT 'CONFIRMED',
  created_at         DATETIME     NOT NULL DEFAULT (UTC_TIMESTAMP()),
  cancelled_at       DATETIME     NULL,
  cancel_reason      ENUM('MEMBER','VEHICLE_UNAVAILABLE','MEMBER_SUSPENDED','OPERATOR') NULL,
  CONSTRAINT fk_book_member  FOREIGN KEY (member_id)
    REFERENCES Members(member_id)   ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_book_vehicle FOREIGN KEY (vehicle_id)
    REFERENCES Vehicles(vehicle_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_book_duration CHECK (end_time >= start_time + INTERVAL 1 HOUR
                                  AND end_time <= start_time + INTERVAL 72 HOUR),  -- BR-03
  CONSTRAINT chk_book_rate     CHECK (booked_hourly_rate > 0),
  CONSTRAINT chk_book_cancel CHECK (
    (status = 'CANCELLED' AND cancelled_at IS NOT NULL AND cancel_reason IS NOT NULL)
    OR (status <> 'CANCELLED' AND cancelled_at IS NULL AND cancel_reason IS NULL)),
  INDEX idx_book_vehicle_time  (vehicle_id, start_time, end_time),               -- BR-02 overlap check
  INDEX idx_book_member_status (member_id, status)                               -- BR-04
) ENGINE = InnoDB;

-- 6. Trips (1:0..1 with Bookings) ---------------------------------------
CREATE TABLE Trips (
  trip_id        INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  booking_id     INT UNSIGNED NOT NULL,
  return_zone_id INT UNSIGNED NULL,                   -- NULL until the trip ends
  actual_start   DATETIME     NOT NULL,
  actual_end     DATETIME     NULL,
  start_km       INT UNSIGNED NOT NULL,
  end_km         INT UNSIGNED NULL,
  start_fuel_pct TINYINT UNSIGNED NOT NULL,
  end_fuel_pct   TINYINT UNSIGNED NULL,
  CONSTRAINT uq_trip_booking UNIQUE (booking_id),
  CONSTRAINT fk_trip_booking FOREIGN KEY (booking_id)
    REFERENCES Bookings(booking_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_trip_return_zone FOREIGN KEY (return_zone_id)
    REFERENCES ParkingZones(zone_id),                 -- no clause: column used in CHECK
  CONSTRAINT chk_trip_end_after_start CHECK (actual_end IS NULL OR actual_end > actual_start),
  CONSTRAINT chk_trip_km              CHECK (end_km IS NULL OR end_km >= start_km),
  CONSTRAINT chk_trip_start_fuel      CHECK (start_fuel_pct BETWEEN 0 AND 100),
  CONSTRAINT chk_trip_end_fuel        CHECK (end_fuel_pct IS NULL OR end_fuel_pct BETWEEN 0 AND 100),
  CONSTRAINT chk_trip_end_together    CHECK (
        (actual_end IS NULL) = (end_km IS NULL)
    AND (actual_end IS NULL) = (end_fuel_pct IS NULL)
    AND (actual_end IS NULL) = (return_zone_id IS NULL))
) ENGINE = InnoDB;

-- 7. Penalties ----------------------------------------------------------
CREATE TABLE Penalties (
  penalty_id   INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  booking_id   INT UNSIGNED  NOT NULL,                -- member reached via booking (3NF)
  penalty_type ENUM('LATE_CANCELLATION','NO_SHOW','LATE_RETURN',
                    'LOW_FUEL','WRONG_ZONE') NOT NULL,
  amount       DECIMAL(10,2) NOT NULL,                -- legal snapshot at issue time
  issued_at    DATETIME      NOT NULL DEFAULT (UTC_TIMESTAMP()),
  note         VARCHAR(255)  NULL,
  CONSTRAINT uq_penalty_booking_type UNIQUE (booking_id, penalty_type),
  CONSTRAINT fk_penalty_booking FOREIGN KEY (booking_id)
    REFERENCES Bookings(booking_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_penalty_amount CHECK (amount > 0)
) ENGINE = InnoDB;

-- 8. DamageReports ------------------------------------------------------
CREATE TABLE DamageReports (
  report_id   INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  vehicle_id  INT UNSIGNED NOT NULL,
  trip_id     INT UNSIGNED NULL,                      -- NULL if found during inspection
  staff_id    INT UNSIGNED NULL,                      -- technician, NULL until assigned
  severity    ENUM('MINOR','MODERATE','SEVERE') NOT NULL,
  description VARCHAR(500) NOT NULL,
  reported_at DATETIME     NOT NULL DEFAULT (UTC_TIMESTAMP()),
  resolved_at DATETIME     NULL,
  CONSTRAINT fk_damage_vehicle FOREIGN KEY (vehicle_id)
    REFERENCES Vehicles(vehicle_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_damage_trip  FOREIGN KEY (trip_id)  REFERENCES Trips(trip_id),   -- no clause: used in CHECK
  CONSTRAINT fk_damage_staff FOREIGN KEY (staff_id) REFERENCES Staff(staff_id),  -- no clause: used in CHECK
  CONSTRAINT chk_damage_resolved_after CHECK (resolved_at IS NULL OR resolved_at > reported_at),
  CONSTRAINT chk_damage_reporter_known CHECK (trip_id IS NOT NULL OR staff_id IS NOT NULL),
  CONSTRAINT chk_damage_resolver_known CHECK (resolved_at IS NULL OR staff_id IS NOT NULL),
  INDEX idx_damage_vehicle_resolution (vehicle_id, resolved_at)
) ENGINE = InnoDB;

-- 9. Payments (trip XOR penalty) ----------------------------------------
CREATE TABLE Payments (
  payment_id      INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trip_id         INT UNSIGNED  NULL,
  penalty_id      INT UNSIGNED  NULL,
  amount          DECIMAL(10,2) NOT NULL,
  method          ENUM('CARD','WALLET') NOT NULL,
  provider_txn_id VARCHAR(64)   NOT NULL,
  idempotency_key VARCHAR(64)   NOT NULL,             -- client-generated, stops double charge (EC-7)
  status          ENUM('PENDING','SUCCEEDED','FAILED','REFUNDED') NOT NULL DEFAULT 'PENDING',
  created_at      DATETIME      NOT NULL DEFAULT (UTC_TIMESTAMP()),
  paid_at         DATETIME      NULL,
  CONSTRAINT uq_payment_provider_txn UNIQUE (provider_txn_id),
  CONSTRAINT uq_payment_idempotency  UNIQUE (idempotency_key),
  -- EC-7: at most one SUCCEEDED payment per trip and per penalty (other rows index as NULL)
  UNIQUE KEY uq_payment_trip_once    ((CASE WHEN status = 'SUCCEEDED' THEN trip_id END)),
  UNIQUE KEY uq_payment_penalty_once ((CASE WHEN status = 'SUCCEEDED' THEN penalty_id END)),
  CONSTRAINT fk_payment_trip    FOREIGN KEY (trip_id)    REFERENCES Trips(trip_id),          -- no clause: used in CHECK
  CONSTRAINT fk_payment_penalty FOREIGN KEY (penalty_id) REFERENCES Penalties(penalty_id),  -- no clause: used in CHECK
  CONSTRAINT chk_payment_one_target CHECK ((trip_id IS NULL) <> (penalty_id IS NULL)),
  CONSTRAINT chk_payment_amount     CHECK (amount > 0),
  CONSTRAINT chk_payment_paid_at    CHECK ((status IN ('SUCCEEDED','REFUNDED')) = (paid_at IS NOT NULL))
) ENGINE = InnoDB;

-- Gapless legal document numbering (W9): see the BO report section.
-- AUTO_INCREMENT assigns surrogate primary keys and can leave gaps.
-- =====================================================================
-- Triggers (rules a CHECK cannot express)
-- =====================================================================
DELIMITER $$

-- BR-14: only CONFIRMED->ACTIVE->COMPLETED, CONFIRMED->CANCELLED, CONFIRMED->NO_SHOW
CREATE TRIGGER trg_booking_status
BEFORE UPDATE ON Bookings
FOR EACH ROW
BEGIN
  IF NEW.status <> OLD.status AND NOT (
       (OLD.status = 'CONFIRMED' AND NEW.status IN ('ACTIVE','CANCELLED','NO_SHOW'))
    OR (OLD.status = 'ACTIVE'    AND NEW.status = 'COMPLETED')) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'trg_booking_status: this status change is not allowed (BR-14)';
  END IF;
END$$

-- BR-12: the trip must match the vehicle and a resolution requires an active technician.
-- Validate closed historical reports on insert and validate new resolutions on update.
CREATE TRIGGER trg_damage_trip_vehicle_ins
BEFORE INSERT ON DamageReports
FOR EACH ROW
BEGIN
  IF NEW.trip_id IS NOT NULL AND NEW.vehicle_id <> (
       SELECT b.vehicle_id FROM Trips t JOIN Bookings b ON b.booking_id = t.booking_id
        WHERE t.trip_id = NEW.trip_id) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'trg_damage_trip_vehicle: the trip was made with a different vehicle';
  END IF;
  IF NEW.resolved_at IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM Staff
        WHERE staff_id = NEW.staff_id AND staff_role = 'TECHNICIAN' AND is_active = TRUE
        FOR SHARE) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Only an active technician can resolve a damage report (BR-12)';
  END IF;
END$$

CREATE TRIGGER trg_damage_trip_vehicle_upd
BEFORE UPDATE ON DamageReports
FOR EACH ROW
BEGIN
  IF NEW.trip_id IS NOT NULL AND NEW.vehicle_id <> (
       SELECT b.vehicle_id FROM Trips t JOIN Bookings b ON b.booking_id = t.booking_id
        WHERE t.trip_id = NEW.trip_id) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'trg_damage_trip_vehicle: the trip was made with a different vehicle';
  END IF;
  IF NEW.resolved_at IS NOT NULL
     AND (NOT (NEW.resolved_at <=> OLD.resolved_at) OR NOT (NEW.staff_id <=> OLD.staff_id))
     AND NOT EXISTS (
       SELECT 1 FROM Staff
        WHERE staff_id = NEW.staff_id AND staff_role = 'TECHNICIAN' AND is_active = TRUE
        FOR SHARE) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Only an active technician can resolve a damage report (BR-12)';
  END IF;
END$$

-- BR-12: MODERATE/SEVERE damage -> MAINTENANCE + cancel future CONFIRMED bookings
CREATE TRIGGER trg_damage_maintenance
AFTER INSERT ON DamageReports
FOR EACH ROW
BEGIN
  IF NEW.resolved_at IS NULL AND NEW.severity IN ('MODERATE','SEVERE') THEN
    UPDATE Vehicles SET status = 'MAINTENANCE'
     WHERE vehicle_id = NEW.vehicle_id AND status = 'AVAILABLE';
    UPDATE Bookings SET status = 'CANCELLED', cancelled_at = NEW.reported_at,
                        cancel_reason = 'VEHICLE_UNAVAILABLE'
     WHERE vehicle_id = NEW.vehicle_id AND status = 'CONFIRMED'
       AND start_time > NEW.reported_at;
  END IF;
END$$

-- BR-12: release a maintenance vehicle only after its last open damage report closes.
CREATE TRIGGER trg_damage_release
AFTER UPDATE ON DamageReports
FOR EACH ROW
BEGIN
  IF OLD.resolved_at IS NULL AND NEW.resolved_at IS NOT NULL THEN
    UPDATE Vehicles SET status = 'AVAILABLE'
     WHERE vehicle_id = NEW.vehicle_id AND status = 'MAINTENANCE'
       AND NOT EXISTS (
         SELECT 1 FROM DamageReports
          WHERE vehicle_id = NEW.vehicle_id AND resolved_at IS NULL
          FOR SHARE);
  END IF;
END$$

-- BR-11: when a trip ends, the car is now parked in the return zone
CREATE TRIGGER trg_trip_end_zone
AFTER UPDATE ON Trips
FOR EACH ROW
BEGIN
  IF NEW.actual_end IS NOT NULL AND OLD.actual_end IS NULL THEN
    UPDATE Vehicles v
      JOIN Bookings b ON b.vehicle_id = v.vehicle_id
       SET v.current_zone_id = NEW.return_zone_id
     WHERE b.booking_id = NEW.booking_id;
  END IF;
END$$

DELIMITER ;

-- =====================================================================
-- Conger views: derived values computed on demand, never stored
-- =====================================================================

-- BR-08: charge each started 15-minute block of the booked duration.
-- Use elapsed seconds so a partial minute still counts toward the next block.
CREATE VIEW v_trip_fees AS
SELECT t.trip_id,
       b.booking_id,
       b.member_id,
       b.vehicle_id,
       (TIMESTAMPDIFF(SECOND, b.start_time, b.end_time) + 899) DIV 900 AS booked_blocks,
       b.booked_hourly_rate,
       ROUND(((TIMESTAMPDIFF(SECOND, b.start_time, b.end_time) + 899) DIV 900)
             * b.booked_hourly_rate / 4, 2)                            AS trip_fee,
       TIMESTAMPDIFF(MINUTE, t.actual_start, t.actual_end)            AS driven_minutes,
       t.end_km - t.start_km                                          AS distance_km,
       EXISTS (SELECT 1 FROM Payments p
                WHERE p.trip_id = t.trip_id AND p.status = 'SUCCEEDED') AS is_paid
  FROM Trips t
  JOIN Bookings b ON b.booking_id = t.booking_id;

-- Penalty paid / unpaid, with the member reached through the booking
CREATE VIEW v_penalty_status AS
SELECT pe.penalty_id,
       pe.booking_id,
       b.member_id,
       pe.penalty_type,
       pe.amount,
       pe.issued_at,
       DATEDIFF(UTC_DATE(), DATE(pe.issued_at))                       AS days_open,
       EXISTS (SELECT 1 FROM Payments p
                WHERE p.penalty_id = pe.penalty_id AND p.status = 'SUCCEEDED') AS is_paid
  FROM Penalties pe
  JOIN Bookings b ON b.booking_id = pe.booking_id;

-- BR-13: unpaid penalty count and oldest unpaid age per member
CREATE VIEW v_member_unpaid_penalties AS
SELECT m.member_id,
       m.first_name,
       m.last_name,
       m.status,
       COUNT(ps.penalty_id)              AS unpaid_count,
       COALESCE(SUM(ps.amount), 0)       AS unpaid_total,
       COALESCE(MAX(ps.days_open), 0)    AS oldest_unpaid_days
  FROM Members m
  LEFT JOIN v_penalty_status ps
         ON ps.member_id = m.member_id AND ps.is_paid = 0
 GROUP BY m.member_id, m.first_name, m.last_name, m.status;

-- Vehicle "in use" is derived from an open trip, not stored as a status
CREATE VIEW v_fleet_status AS
SELECT v.vehicle_id,
       v.plate_no,
       v.brand,
       v.model,
       v.status,
       v.current_zone_id,
       hz.zone_name AS home_zone,
       cz.zone_name AS current_zone,
       (v.home_zone_id <> v.current_zone_id) AS away_from_home,
       EXISTS (SELECT 1 FROM Trips t JOIN Bookings b ON b.booking_id = t.booking_id
                WHERE b.vehicle_id = v.vehicle_id AND t.actual_end IS NULL) AS in_use
  FROM Vehicles v
  JOIN ParkingZones hz ON hz.zone_id = v.home_zone_id
  JOIN ParkingZones cz ON cz.zone_id = v.current_zone_id;

-- Zone occupancy = parked cars (current zone, no open trip) vs capacity
CREATE VIEW v_zone_occupancy AS
SELECT z.zone_id,
       z.zone_name,
       z.capacity,
       COUNT(fs.vehicle_id)                                   AS parked_vehicles,
       ROUND(100 * COUNT(fs.vehicle_id) / z.capacity, 1)      AS occupancy_pct
  FROM ParkingZones z
  LEFT JOIN v_fleet_status fs
         ON fs.current_zone_id = z.zone_id AND fs.in_use = 0
 GROUP BY z.zone_id, z.zone_name, z.capacity;

-- KVKK masking (W9, BO): member data for support staff with direct
-- identifiers partly hidden. Support staff get SELECT on this view only,
-- never on Members, so they see enough to recognise a caller but not the
-- full e-mail, phone or licence number. birth_date and payment_token are
-- left out (data minimisation, KVKK Art. 4). No TCKN or card data is stored.
--   e-mail  ali.yilmaz1@example.test -> a***@example.test (fixed 3 stars hide the length)
--   phone   +90 555 101 1007         -> +90 5** *** **07
--   licence DL-412037                -> **-***037
-- Example grant (run once as root; roles are server-wide, so not in this script):
--   CREATE ROLE IF NOT EXISTS sharewheel_support;
--   GRANT SELECT ON sharewheel.v_members_masked TO sharewheel_support;
CREATE VIEW v_members_masked AS
SELECT m.member_id,
       m.first_name,
       CONCAT(LEFT(m.last_name, 1), '.')                                    AS last_name_initial,
       CONCAT(LEFT(m.email, 1), '***', SUBSTRING(m.email, LOCATE('@', m.email))) AS email_masked,
       CASE WHEN CHAR_LENGTH(m.phone) > 7
            THEN CONCAT(LEFT(m.phone, 5),
                        REGEXP_REPLACE(SUBSTRING(m.phone, 6, CHAR_LENGTH(m.phone) - 7), '[0-9]', '*'),
                        RIGHT(m.phone, 2))
            ELSE REPEAT('*', CHAR_LENGTH(m.phone)) END                      AS phone_masked,
       CASE WHEN CHAR_LENGTH(m.license_no) > 5
            THEN CONCAT(REGEXP_REPLACE(LEFT(m.license_no, CHAR_LENGTH(m.license_no) - 3),
                                       '[[:alnum:]]', '*'),
                        RIGHT(m.license_no, 3))
            ELSE REPEAT('*', CHAR_LENGTH(m.license_no)) END                 AS license_masked,
       (m.payment_token IS NOT NULL)                                        AS has_payment_method,
       m.status,
       m.created_at,
       m.activated_at
  FROM Members m;
