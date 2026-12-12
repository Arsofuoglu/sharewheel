# Open items before submission

`sql/01_schema_ddl.sql` is final. Please base your work on that version.

## AID (akif-nrl)

**Tonight, Sat 12 Dec**
- [ ] `sql/02_data_seed.sql`: 50–100+ coherent rows across the core tables.
  - Write the column names in every `INSERT`.
  - `ACTIVE` and `SUSPENDED` members need `activated_at` (age 21+ and licence 2+ years on that date).
  - `CANCELLED` bookings need both `cancelled_at` and `cancel_reason`. All other bookings must leave both `NULL`.
  - `DAMAGE` is no longer a penalty type.
  - Insert bookings with their final status. The status trigger only checks updates.
  - The return-zone trigger also works only on updates, so set `Vehicles.current_zone_id` to the zone of the car's last trip.
  - Resolved damage reports need an active `TECHNICIAN` as `staff_id`.
  - An open `MODERATE` or `SEVERE` report sends the car to `MAINTENANCE` and cancels its future `CONFIRMED` bookings.
  - Times are UTC. Use fictional people with `@example.test` addresses.

**Sun 13 Dec, 16:00**
- [ ] `sql/03_business_queries.sql`: 5+ queries using joins, aggregates, window functions and CTEs, plus one `SELECT ... FOR UPDATE` transaction. Add the business question above each query.
- [ ] `report/AID.docx`: seed summary, queries with results, concurrency, and the AI audit of the final DDL (strengths and weaknesses). Share the audit as soon as it is ready, because every reflection depends on it.
- [ ] Your paragraph in `report/reflections.md`.

## BO (iam-goktug)

**Sun 13 Dec, 16:00**
- [ ] Accept the repository invitation.
- [ ] `report/BO.docx`:
  - **Differentiation:** which operational, compliance or financial problems of existing car-sharing tools does ShareWheel solve?
  - **Traceability matrix:** BR-01 to BR-14, each mapped to its exact table, column, constraint, trigger or app transaction.
  - **KVKK:** how personal data is masked (e-mail, phone, licence number). We store no TCKN or card numbers. Say that the audit log and column encryption proposed in Lab 2 are out of scope, and why.
  - **Gapless numbering:** why `AUTO_INCREMENT` can leave gaps, and how to number legal documents without gaps.
- [ ] Your paragraph in `report/reflections.md`.

## DD (ahmtberk)
- [ ] After the AI audit: extend your reflection so that it evaluates the audit's feedback on the schema.

## CED (Arsofuoglu)
- [ ] Test the app with the real seed data and retake the screenshots.
- [ ] After the AI audit: reflection from the UX point of view.
- [ ] Merge `Squad_27_FinalReport.pdf` with the GitHub link on page 1.
