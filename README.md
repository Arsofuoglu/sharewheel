# ShareWheel

Hourly car-sharing and fleet management system: a normalized MySQL 8 database with a live client application.

CEN3007 Database Systems I · Fall 2026 · Squad 27 · Final Project (Lab 3)

## Repository layout

| Path | Contents | Owner |
|---|---|---|
| `sql/01_schema_ddl.sql` | Database, 9 tables, constraints, triggers, Conger views | DD |
| `sql/02_data_seed.sql` | 50–100+ coherent seed rows | AID |
| `sql/03_business_queries.sql` | 5+ analytics queries (joins, window functions, CTEs) and a `SELECT ... FOR UPDATE` transaction | AID |
| `app/` | Client application connected to the live MySQL database | CED |
| `report/` | Report sections and the four member reflections | All |

## Setup

### Requirements
- MySQL Server 8.0.16 or later and MySQL Workbench
- Python 3.10 or later (for the app)

### 1. Create the database
In MySQL Workbench, open and execute the scripts in order:

1. `sql/01_schema_ddl.sql`: creates the `sharewheel` database from scratch (re-runnable)
2. `sql/02_data_seed.sql`: loads the sample data
3. `sql/03_business_queries.sql`: runs the analytics queries

Or from a terminal:

```
mysql -u root -p < sql/01_schema_ddl.sql
mysql -u root -p sharewheel < sql/02_data_seed.sql
```

All times are stored in UTC. For manual queries in Workbench, run `SET time_zone = '+00:00';` first and use `UTC_TIMESTAMP()` instead of `NOW()`.

### 2. Run the app
```
python -m venv .venv
.venv\Scripts\activate
pip install -r app/requirements.txt
python app/app.py
```
Create a `.env` file with your MySQL login first, then open http://127.0.0.1:5000. Details: `app/README.md`.

## Team

| Role | GitHub |
|---|---|
| Business Owner (BO) | [iam-goktug](https://github.com/iam-goktug) |
| Database Designer (DD) | [ahmtberk](https://github.com/ahmtberk) |
| AI Developer (AID) | [akif-nrl](https://github.com/akif-nrl) |
| Client & Endpoint Developer (CED) | [Arsofuoglu](https://github.com/Arsofuoglu) |

Full names are in the submitted report.

## Working rules
- Edit only the files you own (see the table above). This avoids merge conflicts.
- No git? Use GitHub's **Add file → Upload files** on the right folder.
- Never commit passwords. The app reads its database password from a local `.env` file, which is git-ignored.

## Deadlines (submission: Monday 14 December 2026, 09:00)

Details of the open items: [`report/TODO.md`](report/TODO.md).

| Due | What | Who |
|---|---|---|
| Fri 11 Dec, 18:00 | `01_schema_ddl.sql` runs without errors in Workbench; final ERD | DD |
| Sat 12 Dec, 23:59 | `02_data_seed.sql` | AID |
| Sun 13 Dec, 16:00 | `03_business_queries.sql`, AI audit (pros and cons) | AID |
| Sun 13 Dec, 16:00 | Differentiation, traceability matrix, KVKK masking, gapless numbering | BO |
| Sat 12 Dec, 18:00 | Normalization proofs (1NF → 2NF → 3NF) for 3 tables | DD |
| Sat 12 Dec | Working app: CRUD, MySQL error handling (1062, 1451, 1452), dashboard | CED |
| Sun 13 Dec, 16:00 | One-paragraph reflection on the AI audit | All |
| Sun 13 Dec, evening | Merged `Squad_27_FinalReport.pdf` and rehearsal | All |
