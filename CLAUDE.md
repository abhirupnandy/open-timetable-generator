# CLAUDE.md

Guidance for AI coding agents working in this repository. `AGENTS.md` is a symlink to this file, so edit `CLAUDE.md` only.

## What this is

Open Timetable Generator: an institutional (multi-school university) timetable app.

- **Backend**: Django 5.2 JSON API under `/api/v1` on port **8001** (`django_project/`, `accounts/`, `records/`, `timetable/`).
- **Solver**: framework-neutral Python in `app/`. It uses a Google OR-Tools CP-SAT model, an independent validator, a score report, and CSV/Excel/PDF exports.
- **Frontend**: Next.js 16 + React 19 + TypeScript + TanStack Query in `frontend/` on port **5090**. It proxies `/api/*` to Django through the `BACKEND_URL` rewrite in `frontend/next.config.ts`.
- Python **3.14** (pinned to `>=3.14,<3.15`), managed with **uv**. Node 22 in CI.

## Commands

```bash
uv sync --locked
uv run --locked alembic upgrade head            # create/upgrade schema (data/open_timetable.db)
uv run --locked python manage.py verify_schema  # Django mappings match the Alembic schema
uv run --locked python manage.py runserver 127.0.0.1:8001
uv run --locked python manage.py create_account [--school-id N]   # omit for a global admin

cd frontend && npm ci && npm run dev            # http://localhost:5090 (hot reload)
```

Checks (these mirror `.github/workflows/quality.yml`; run the relevant ones before you call work done):

```bash
uv run ruff check .                              # line-length 100, rules E,F,I,B,UP
uv run pytest                                    # full backend suite
uv run pytest tests/optimisation/test_solver.py -q   # single file
uv run pytest -k some_name -q                    # single test
uv run python manage.py check && uv run pytest tests/django -q
uv run pytest tests/integration/test_seeded_solver.py -q   # 20 s sample-data solve
cd frontend && npm run typecheck && npm test -- --run && npm run build
```

Other entry points: `uv run python -m app.run_timetable [--config my.toml --output-dir output]` (CLI solve) and `uv run python -m app.data_io template|import|export <file.xlsx>`. Use `scripts/generate_sample_data.py` to regenerate `samples/sample_data.xlsx`.

## Architecture

### Database: two ORMs over one schema (important)

- **Alembic + SQLAlchemy own the schema.** Migrations are in `migrations/versions/` and the SQLAlchemy models are in `app/db/models/`. Nothing calls `create_all()`.
- **Django models are unmanaged mappings** (`managed = False`) in `records/models.py`, `accounts/models.py` and `timetable/models.py`. Never use `makemigrations`/`migrate`.
- A schema change therefore touches **all three**: an Alembic migration, the SQLAlchemy model and the Django mapping. Run `verify_schema` and `tests/db/test_migrations.py` afterwards.
- SQLAlchemy is still used at runtime by `app/data_io` (workbook import/export), `app/run_timetable.py`, `app/domain/db_input.py` and many tests. Django code uses `timetable/services.py`, which adapts Django ORM rows into the same `TimetableInput` contract.
- `DATABASE_URL` may be `sqlite:///…` (dev default) or `postgresql://…`. `OUTPUT_DIR` defaults to `output/`.

### Request → run lifecycle

1. The frontend calls `POST /api/v1/timetable/runs` → `timetable/views.py` → `timetable/run_service.py` (`DjangoRunService`).
2. The run service spawns **`python -m app.solver_worker <run_id> <config_json>`** as a separate OS process, with `DATABASE_URL`/`OUTPUT_DIR` in its environment. Only one run can be active at a time.
3. The worker (`app/solver_worker.py` → `app/django_worker.py::execute_run`) sets up Django, builds the input, solves, validates and exports. It writes stage, log and heartbeat to the `timetable_runs` row and its files to `output/runs/<id>/`.
4. Cancellation sends SIGTERM to the worker. The handler sets a `threading.Event` (registered at import time on purpose). Do not move that registration later.
5. The UI polls `GET /api/v1/timetable/runs/{id}`. At startup, runs interrupted by a server restart are marked failed.

### Solver (`app/`)

- `app/core/timetable_config.py`: a Pydantic model for `config/timetable.toml` that rejects unknown keys. Every optional constraint is configured there (off/soft/hard, weights). The Constraints page edits this file through `/timetable/config`, and the form is generated from its JSON schema.
- `app/domain/`: a solver-independent model. It covers candidate generation (`candidates.py`, `room_*`, `scheduling_candidate_domains.py`), where infeasible options are filtered out before CP-SAT. It also holds the group hierarchy/populations, pre-solve `diagnostics.py`, and the post-solve `validator.py`.
- `app/optimisation/`: `model_context.py` builds the model (exactly-once and overlap constraints), `constraints.py` holds all hard/flexible/soft builders, `solver.py` builds and solves, and `penalties.py` independently recomputes penalties for `score_report.py`.
- **`CONSTRAINTS.md` is the reference for what is enforced and where.** Read it before solver work. Per that file, `theory_sessions.py`, `subject_spreading.py`, `student_free_periods.py`, `faculty_time_preferences_objective.py` and `build_faculty_workload_objective()` are dead code that the active solver path doesn't use.
- When you add a soft constraint, add the config field, the builder in `constraints.py`, an independent calculator in `penalties.py`, and tests. The score report compares the solver value with the calculator value.
- Student populations: a group session is attended by all its leaf batches. A parent group conflicts with its batches, but sibling batches may run in parallel.

### Auth and multi-school scoping

- Custom token/cookie auth in `accounts/` (not Django sessions). `django_project/middleware.py` bypasses CSRF for `/api/v1/*`.
- Roles include `ADMIN` and `FACULTY`. An `ADMIN` with `school_id = NULL` is **global**. A user with a `school_id` is school-scoped, and faculty users are scoped through their faculty record.
- Use the helpers in `accounts/scope.py` (`user_school_ids`, `scope_queryset`, `room_scope_queryset`) for every list/detail endpoint. Rooms are visible to a school when they are its own, `is_shared`, or allocated through `RoomAllocation`. Only global admins manage schools, rooms, allocations, accounts, and institution-wide run controls and constraint settings.
- Run results are stored globally. `timetable/views.py` filters run payloads and PDFs with `scoped_result` using the school recorded with each session. CSV/Excel downloads are rebuilt per request by `timetable/exports.py` (`scoped_result` + `render_export`): school accounts get only their school's courses, and global admins get everything with a School column. `score_report.json` and `input_snapshot.json` are global-admin only. Keep any new run-output endpoint scoped the same way.

### Data import (`app/data_io/`)

- `spec.py` is the single source of truth for the workbook (sheets, columns, enums). Keep the template, `samples/sample_data.xlsx`, the export and the importer aligned. There are **two** importer/exporter pairs: `app/data_io/importer.py` + `workbook.export_rows` (SQLAlchemy: CLI and tests) and `timetable/django_workbook.py` (Django: the web UI). A new column must be added to both.
- `samples/sample_data.xlsx` is generated by `scripts/generate_sample_data.py` through `build_workbook`. Regenerate it after changing the spec or the styling, and don't edit it by hand.
- Records reference each other by **code** (school code, course code, group code, faculty employee ID, room code), never by DB id.
- Import validates the whole workbook first and reports errors by sheet/row/column. It then replaces all scheduling data in one transaction while preserving login accounts.

### Frontend (`frontend/`)

- `app/[[...slug]]/page.tsx` → `app/LegacyShell.tsx` mounts the client-side SPA in `src/App.tsx`. Routing is client-side with views in `src/views/`, the API client in `src/lib/api.ts`, and types in `src/lib/types.ts`.
- **Read `frontend/AGENTS.md` before any Next.js work.** This Next.js version has breaking changes compared with older releases, and the docs are in `frontend/node_modules/next/dist/docs/`. `next dev` regenerates that file.
- Tests use Vitest + Testing Library in `src/app.test.tsx` and `src/lib/*.test.ts`, with fixtures in `src/test/`.
- Next.js serves the UI, and Django serves the API and health endpoint.

## Conventions and gotchas

- Tests never touch `data/open_timetable.db`. They use temporary SQLite databases, and realistic-data tests import `samples/sample_data.xlsx` through the `seeded_session_factory` fixture in `tests/conftest.py`. That fixture builds the schema with `alembic upgrade head`, not `create_all`, because the importer uses raw SQL on tables only the migrations define. If you change the sample workbook, update the hard-coded counts in `tests/domain/test_db_input.py`.
- Coverage expectations: solver changes go in `tests/optimisation/` and `tests/domain/`, Django behaviour in `tests/django/`, and UI behaviour in `frontend/src/app.test.tsx`.
- `tests/api/` only contains stale `__pycache__`. The old FastAPI tests are gone.
- `README.md` is user-facing setup, `README_DEV.md` is the developer guide, `todo.md` is the backlog, `django-port.md` and `timetable-solver-change-spec.md` are design notes, and `docs/` holds per-constraint write-ups.
- `.env`, `*.db`, `output/` and `data/backups/` are gitignored. Don't commit generated exports or databases.
- Commit only when asked. The default branch is `master`.
