# Developer guide

## Architecture and startup

Symfony owns HTTP routes, authorization, database writes, workbooks, run artifacts, and the worker queue. Twig and EasyAdmin serve the user interface from `front/`.

Keycloak stores credentials and issues the JWTs. The timetable database stores identity links, school scope, and scheduling data. The worker launches the independent Python solver and validator commands.

Follow the portal and Keycloak setup guides to start the services. SQLAlchemy models in `app/db/models/` and Alembic migrations own the database schema. Apply migrations with `uv run --locked alembic upgrade head`. [Symfony setup](front/README.md) [Keycloak setup](deploy/keycloak/README.md)

## Data workflow

The workbook schema lives in `app/data_io/spec.py`. Run `uv run --locked python -m app.export.symfony_workbook` to regenerate the Symfony workbook contracts after changing the Python spec. Regenerate `samples/sample_data.xlsx` with `uv run --locked python scripts/generate_sample_data.py` after changing the workbook spec or styling. Update the expected counts in `tests/domain/test_db_input.py` when the sample data changes. Workbook import replaces scheduling data in one transaction while preserving login accounts. Account scopes follow the workbook school code, and replacement workbooks must include schools with login accounts.

The Symfony School Records cleanup deletes selected batches, schools, or all scheduling data. PostgreSQL cascades school-owned records and scoped timetable profiles, and retains rooms with a nullable school link.

## Checks

Set `TEST_DATABASE_URL` to a separate PostgreSQL database. Its role needs permission to create schemas. The tests apply Alembic migrations in isolated schemas and remove the schemas after use. CI uses PostgreSQL 18.

```bash
uv run --locked ruff check .
php front/bin/console lint:container
php front/bin/console lint:twig front/templates
php front/tests/keycloak_client.php
uv run --locked pytest
```

The schema and seeded solver tests can also run on their own.

```bash
uv run --locked pytest tests/db/test_migrations.py -q
uv run --locked pytest tests/integration/test_seeded_solver.py -q
```

Build the active portal assets from `front/`.

```bash
cd front
npm ci
npm run build
```

## Room tenancy

Rooms belong to a school and may be shared. Global administrators manage room allocations. Both the solver and manual edits use the course school’s own, shared, or actively allocated rooms. Other schools can view shared/allocated room occupancy, but cannot edit another school’s room.

## Solver constraints and diagnostics

The database enforces one active run. The worker writes stage, log and heartbeat to the run record. Export files live in `output/runs/<id>/` by default. The run page displays queueing, loading, solving and validating stages, live elapsed time, CP-SAT statistics, penalties and export links. Infeasible runs include presolve diagnostics, enabled optional hard constraints, model statistics and native CP-SAT response diagnostics.

The [configuration model](app/core/timetable_config.py) defines supported settings. The model enforces session placement and faculty, student, and room overlaps. Candidate generation applies calendar availability, group blocks, room eligibility and capacity, delivery modes, and locks. See the [candidate builder](app/domain/scheduling_candidate_domains.py) and [model context](app/optimisation/model_context.py).

The [constraint builders](app/optimisation/constraints.py) apply configurable hard rules and objective terms. The [independent validator](app/domain/validator.py) checks placements, and [penalty calculators](app/optimisation/penalties.py) recompute objective values for the score report. Keep solver changes covered by `tests/optimisation/` and `tests/domain/`. The Symfony integration test imports and round-trips the SoAI workbook before running the solver.
