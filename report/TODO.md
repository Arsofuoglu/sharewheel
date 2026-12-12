# Open items before submission

`sql/01_schema_ddl.sql` has its final tables. Please base your work on that version. Pull the latest version of the repository before you start, then work through the list under your role.

## AID (akif-nrl)

- [x] `sql/02_data_seed.sql` (552 rows, checked against BR-01 to BR-13)
- [x] `sql/03_business_queries.sql` (7 queries and the `FOR UPDATE` transaction)

**Sun 13 Dec, 16:00**
- [ ] `sql/03_business_queries.sql`, Part B: use member 8 instead of member 9 in session B. Member 9 already has an open booking (BR-04), so the second insert is refused even without the lock.
- [ ] `report/AID.docx`: the draft is complete and its numbers match the database. Before uploading:
  - Section 3: member 9 becomes member 8. "Without the transaction" becomes "Without `FOR UPDATE`". Add the `SELECT COUNT(*) INTO @open_bookings` line to the listing.
  - Section 4: MySQL 8.0 becomes 8.4.
  - W2: the generated column with a `UNIQUE` index was tested on MySQL 8.4.9 with the seed data. It rejects a second `SUCCEEDED` payment with error 1062.
  - Section 1: 13 of the 14 `FAILED` payments were retried; the other one is still outstanding. Not every car is booked in each quarter of the period (car 28 is retired).
- [ ] Your paragraph in `report/reflections.md`.

## BO (iam-goktug)

**Sun 13 Dec, 16:00**
- [ ] Accept the repository invitation.
- [ ] `report/BO.docx`:
  - **Differentiation:** which operational, compliance or financial problems of existing car-sharing tools does ShareWheel solve?
  - **Traceability matrix:** BR-01 to BR-14, each mapped to its exact table, column, constraint, trigger or app transaction.
  - **KVKK:** how personal data is masked (e-mail, phone, licence number). We store no TCKN or card numbers. Say that the audit log and column encryption proposed in Lab 2 are out of scope, and why.
  - **Masking view:** write `v_members_masked` (audit finding W9) and send it to the DD for `01_schema_ddl.sql`.
  - **Gapless numbering:** why `AUTO_INCREMENT` can leave gaps, and how to number legal documents without gaps.
- [ ] Your paragraph in `report/reflections.md`.

## DD (ahmtberk)
- [ ] `sql/01_schema_ddl.sql` still has two `TODO` comments (audit finding W9). Replace the one at the end with the BO's `v_members_masked` view. Replace the numbering one with a short note that points to the BO section, so no table changes and the ERD stays valid.
- [ ] After the AI audit: extend your reflection so that it evaluates the audit's feedback on the schema.

## CED (Arsofuoglu)
- [x] Test the app with the real seed data and retake the screenshots.
- [ ] After the AI audit: reflection from the UX point of view.
- [ ] Merge `Squad_27_FinalReport.pdf` with the GitHub link on page 1.
