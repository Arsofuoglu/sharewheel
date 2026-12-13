# ShareWheel

Hourly car-sharing and fleet management system: a normalized MySQL 8 database with a live client application.

CEN3007 Database Systems I · Fall 2026 · Squad 27 · Final Project (Lab 3)

## Repository layout

| Path | Contents | Owner |
|---|---|---|
| `sql/01_schema_ddl.sql` | Database, 9 tables, constraints, triggers, Conger views, KVKK masking view | DD |
| `sql/02_data_seed.sql` | 552 coherent seed rows | AID |
| `sql/03_business_queries.sql` | 7 analytics queries (joins, window functions, CTEs) and a `SELECT ... FOR UPDATE` transaction | AID |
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
