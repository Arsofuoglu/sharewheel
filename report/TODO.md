# Open items before submission

Everything we need from each other is in this file, so there are no separate messages. Pull the latest version of the repository before you start, work through the list under your role, and tick an item when it is done.

**Changed on 12 Dec: `sql/01_schema_ddl.sql`.** It fixes two AI audit findings. Run 01 and 02 again after you pull. Table and column names are the same, so 02, 03 and the app work without changes (all tested).
- W2, double payment: two functional `UNIQUE` indexes on `Payments` allow only one `SUCCEEDED` payment per trip and per penalty.
- W5, time zones: `created_at` (Members, Bookings, Payments), `Penalties.issued_at` and `DamageReports.reported_at` are now `DATETIME` in UTC instead of `TIMESTAMP`.

## AID (akif-nrl)

- [x] `sql/02_data_seed.sql` (552 rows, checked against BR-01 to BR-13)
- [x] `sql/03_business_queries.sql` (7 queries and the `FOR UPDATE` transaction)

**Sun 13 Dec, 16:00**
- [x] `sql/03_business_queries.sql`, Part B: use member 8 instead of member 9 in session B. Member 9 already has an open booking (BR-04), so the second insert is refused even without the lock.
- [x] Upload `report/AID.docx`. The 12 Dec draft was checked: its tables match the database. Correct these points first:
  - Section 3: member 9 becomes member 8. "Without the transaction" becomes "Without `FOR UPDATE`". Add the `SELECT COUNT(*) INTO @open_bookings` line to the listing.
  - Section 4: MySQL 8.0 becomes 8.4.
  - Add a "Status" line under three weaknesses. W2 and W5 are fixed in the new `01_schema_ddl.sql` (see the top of this file). W7 (zone capacity): the app now warns when the return zone is full. The audit describes the old file, so say that its line numbers refer to the version before 12 Dec.
  - Introduction, W2, "Overall" and section 5: they still say that double payment is blocked only by the app and that the W2 proposal is untested. It is now in the DDL and tested.
  - W9: the numbering stays a written explanation in the BO section, so remove the `DocumentSequences` table from the recommendation.
  - Section 1: 13 of the 14 `FAILED` payments were retried; the other one is still outstanding. Not every car is booked in each quarter of the period (car 28 is retired).
- [x] Your paragraph in `report/reflections.md`.

## BO (iam-goktug)

**Sun 13 Dec, 16:00**
- [ ] Accept the repository invitation.
- [ ] `report/BO.docx`:
  - **Differentiation:** which operational, compliance or financial problems of existing car-sharing tools does ShareWheel solve?
  - **Traceability matrix:** BR-01 to BR-14, each mapped to its exact table, column, constraint, trigger or app transaction.
  - **KVKK:** how personal data is masked (e-mail, phone, licence number). We store no TCKN or card numbers. Say that the audit log and column encryption proposed in Lab 2 are out of scope, and why.
  - **Masking view:** write `v_members_masked` (audit finding W9) directly into `sql/01_schema_ddl.sql`, in place of the `TODO` comment at the end of the file.
  - **Gapless numbering:** why `AUTO_INCREMENT` can leave gaps, and how to number legal documents without gaps.
- [ ] Your paragraph in `report/reflections.md`.

## DD (ahmtberk)

**Sun 13 Dec, 16:00**
- [ ] Read the two fixes in `sql/01_schema_ddl.sql` (see the top of this file) and change anything you disagree with. You will explain this file at the defense.
- [ ] `report/DD.docx`: change the five time columns from `TIMESTAMP` to `DATETIME` in the ERD, and add both fixes to the changelog. Run the new script once and update the "Final DDL review" paragraph.
- [ ] `sql/01_schema_ddl.sql` still has two `TODO` comments (audit finding W9). The BO replaces the one at the end with the `v_members_masked` view; check that it runs. Replace the numbering one with a short note that points to the BO section, so no new table is needed.
- [ ] After the AI audit: extend your reflection so that it evaluates the audit's feedback on the schema.

## CED (Arsofuoglu)
- [x] Test the app with the real seed data and retake the screenshots.
- [x] After the AI audit: reflection from the UX point of view.
- [ ] Merge `Squad_27_FinalReport.pdf` with the GitHub link on page 1.
