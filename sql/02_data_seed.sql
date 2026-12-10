-- =====================================================================
-- ShareWheel · 02_data_seed.sql
-- Owner: AID. Run after 01_schema_ddl.sql.
--
-- Goal (Lab 3 spec): 50–100+ coherent, statistically valid rows across
-- the core entities. Rows must respect every CHECK, UNIQUE and FK in
-- 01_schema_ddl.sql and the business rules (e.g. no overlapping
-- CONFIRMED/ACTIVE bookings on one vehicle, trips only for ACTIVE or
-- COMPLETED bookings, payments linked to exactly one trip or penalty).
-- =====================================================================

USE sharewheel;

-- TODO (AID): INSERT statements, parent tables first:
-- ParkingZones -> Vehicles -> Staff -> Members -> Bookings -> Trips
-- -> Penalties -> DamageReports -> Payments
