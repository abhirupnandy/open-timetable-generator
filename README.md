# Open Timetable Generator

Open Timetable Generator schedules classes across multiple schools. Symfony serves the timetable portal and scheduling API. PostgreSQL stores the scheduling records and run history. Keycloak manages credentials and issues signed tokens through a separate PostgreSQL database. A Symfony worker starts Python when it needs to solve or validate a timetable with OR-Tools CP-SAT.

## Run locally

1. Install PHP 8.4 or later with PostgreSQL, Intl, GD, and Zip extensions, plus Composer, Node.js 22, npm, Docker Compose, and uv.
2. Copy `.env.example` to `.env` and set the timetable PostgreSQL connection URL. Run `uv sync --locked` and `uv run --locked alembic upgrade head`.
3. Start Keycloak and configure the Symfony portal as described in the Keycloak setup. [Keycloak setup](deploy/keycloak/README.md)
4. Install the portal dependencies, build the assets, and run the portal and its queue worker in separate processes. [Symfony setup](front/README.md)

The portal is available at <http://127.0.0.1:8080/>. A fresh installation needs a Keycloak user with the `ADMIN` client role linked to a global timetable profile.

## Scheduling workflow

- **Imports** accepts replacement scheduling workbooks, adds synthetic datasets, and imports student rosters. Download the corrected SoAI sample there. Importing the sample enables the SoAI timetable profile.
- **School records** manages schools, courses, groups, subjects, faculty, rooms, and assignments. Use workbook sheets for room allocations, unavailability, group blocked slots, and session locks.
- **Generate** queues runs and reports progress and validation failures. Use **Run history** to open, edit, publish, export, and delete runs with their files.
- **Timetable** shows the published schedule scoped to the signed-in account. Faculty can see their own timetable and eligible school colleagues. Students see classes associated with their enrollment through group and batch memberships.

## Workbook format

The required sheets are Schools, Courses, Faculty, Rooms, Subjects, Groups, and Assignments. Optional sheets cover student memberships, room allocations, unavailability, group blocks, and locked sessions. Use record codes and faculty employee IDs for references. Subjects with a blank school code are shared. Use Excel text cells for enrollment numbers with leading zeros.

A roster workbook has a **Students** sheet with `enrollment_number` and `name`. In **Imports → Student roster**, choose a group or batch and enter the email domain. Each enrollment number identifies one student across all of their memberships. [Sample workbook](samples/sample_data.xlsx)

## API and deployment

Symfony serves JWT-authenticated reads under `/api/v1`. Send a Keycloak access token in the `Authorization: Bearer` header. Account details are available at `/api/v1/auth/me`, run history at `/api/v1/timetable/runs`, and scheduling records at endpoints such as `/api/v1/schools`. The portal’s write forms use Symfony sessions and CSRF protection.

In production, serve `front/public` through a TLS web server with PHP-FPM, and supervise the worker separately. The included launch script starts the configured PHP-FPM binary or the Symfony queue worker. Back up both PostgreSQL databases and the timetable output directory. [Production and migration notes](MIGRATE.md)

The standalone Python CLI remains available for offline workbook and solver operations. [Developer guide](README_DEV.md)
