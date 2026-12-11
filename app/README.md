# ShareWheel app

Owner: CED. A Flask web app connected to the live MySQL `sharewheel` database. It has two clients on top of one REST API:

- **Staff console** (server-rendered pages): dashboard, CRUD screens, bookings and trips, payments, damage reports, and a Lab page for the live defense.
- **Member app** (`/app`): a phone-style client that talks only to the JSON API, as in the 3-tier design of Assignment 1 §2.1.

Every page has a **SQL panel** on the right that shows each statement the app sent to MySQL, with row counts, timings, locks (`FOR UPDATE`), trigger effects and errors.

## Run it

You need the database first: run `sql/01_schema_ddl.sql` and `sql/02_data_seed.sql` (see the main README).

1. Install Python 3.10 or later.
2. In the repository root, create a virtual environment and install the packages:
   ```
   python -m venv .venv
   .venv\Scripts\activate          (macOS/Linux: source .venv/bin/activate)
   pip install -r app/requirements.txt
   ```
3. Create a file named `.env` in the repository root (it is git-ignored, never commit it):
   ```
   DB_HOST=127.0.0.1
   DB_PORT=3306
   DB_USER=your_mysql_user
   DB_PASSWORD=your_mysql_password
   DB_NAME=sharewheel
   ```
4. Start the app and open http://127.0.0.1:5000
   ```
   python app/app.py
   ```

## Files

| File | Role |
|---|---|
| `app.py` | Creates the Flask app, JSON format, error handlers |
| `db.py` | Connection, logging cursor for the SQL panel, `transaction()` helper, MySQL error translation |
| `services.py` | Business transactions (booking with row locks, trip start and end, payments, damage, scheduled jobs) |
| `api.py` | JSON endpoints under `/api` |
| `pages.py` | HTML pages: CRUD, workflow screens, dashboard, Lab |
| `clock.py` | Application clock (see below) |
| `templates/`, `static/` | Pages, styles and the SQL panel script |

## REST endpoints (Assignment 1 §2.1)

| Method | Endpoint | Rules |
|---|---|---|
| POST | `/api/auth/register` | BR-01 (account starts PENDING) |
| PATCH | `/api/members/{id}/activate` | BR-01 (age 21+, licence 2+ years) |
| GET | `/api/zones/{id}/vehicles?from=&to=` | BR-02, BR-05 |
| POST | `/api/bookings` | BR-02 to BR-05, transaction with `SELECT ... FOR UPDATE` |
| DELETE | `/api/bookings/{id}` | BR-06, BR-14 |
| POST | `/api/bookings/{id}/trip` | BR-07, BR-14, EC-2 |
| PATCH | `/api/trips/{id}/end` | BR-08 to BR-11 |
| POST | `/api/payments` | BR-08, EC-5, EC-7 (idempotency key) |
| GET | `/api/members/{id}/penalties` | BR-13 |
| POST | `/api/vehicles/{id}/damage-reports` | BR-12 (trigger) |
| PATCH | `/api/damage-reports/{id}/resolve` | BR-12 (technician only) |
| PATCH | `/api/vehicles/{id}/relocate` | BR-11 |
| GET | `/api/admin/fleet-status` | views |
| POST | `/api/admin/jobs/run` | BR-07, BR-13 (scheduled jobs, run on demand) |

Authentication (JWT in A1) is out of scope for the course demo: the member or staff id is sent in the request, and `/members/me/penalties` becomes `/members/{id}/penalties`.

## Error handling

MySQL errors are caught in one place (`db.translate`) and turned into an HTTP status and a message a user can act on. The raw MySQL code and message are shown next to it.

| MySQL | Meaning | HTTP | Example message |
|---|---|---|---|
| 1062 | Duplicate UNIQUE value | 409 | "This e-mail address is already registered." |
| 1451 | Parent row still referenced | 409 | "This member has bookings, so the row cannot be deleted. Close the account instead." |
| 1452 | Referenced row does not exist | 422 | "The selected home zone does not exist." |
| 3819 | CHECK constraint failed | 422 | "A booking must last at least 1 hour and at most 72 hours." |
| 1644 | Trigger `SIGNAL` | 409 | "this status change is not allowed (BR-14)" |
| 1048 | NOT NULL column left empty | 422 | "Email is required." |
| 1213 / 1205 | Deadlock / lock timeout | 503 | The booking transaction retries up to 3 times first |

The forms do not validate in the browser on purpose: the database is the single source of truth.

## Application clock

Time rules (15-minute lead time, free cancellation until 60 minutes before, no-show after 15 minutes, late return) use `clock.now()` and pass the time to SQL explicitly. The clock can be moved forward from the top bar or the Lab page, so these rules can be shown live without waiting. All DATETIME values are stored in UTC (A1 EC-6) and shown in local time (UTC+3).

## Lab page (for the defense)

- Runs one failing statement for each of 1062, 1451, 1452, 3819 and 1644 and shows the raw and the friendly message.
- Concurrency demo: two threads with separate connections book the same car at the same moment. With `FOR UPDATE` the second waits (visible in the SQL panel) and gets 409; without locks both pass the overlap check (that run is rolled back).
- Runs the scheduled jobs (BR-07 no-shows, BR-13 suspensions).
