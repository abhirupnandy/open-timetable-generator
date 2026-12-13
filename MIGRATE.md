# Symfony cutover

Symfony owns the portal, scheduling records, workbook and roster operations, accounts, settings, run history, and downloads. The Symfony queue runs `app.solve_job` to generate timetables and `app.validate_job` to validate manual edits. Python uses SQLAlchemy for solver input and Alembic for schema maintenance. Historical run rows retain their original executor label.

## Existing installations

1. Let any active runs from the previous backend finish and back up the timetable database and configured output directory.
2. Apply the existing Alembic upgrade path with `uv run --locked alembic upgrade head`.
3. Configure the Symfony app database URL and the Keycloak issuer, client ID, secret, and audience. Link account profiles to the Keycloak user ID and assign the matching Keycloak client role.
4. Point `TIMETABLE_OUTPUT_DIR` to the directory containing existing `runs/` artifacts. Keep the existing timetable settings in `config/timetable.json`.
5. Serve Symfony from `front/public` and supervise `scripts/start_production.sh worker`. Direct clients to the Symfony portal on the configured Keycloak portal URL. The Symfony portal replaces the previous API server and client.

## Production configuration

Build the Twig portal assets with `npm ci && npm run build` in `front/` and install Composer dependencies. Set `APP_ENV=prod`, a deployment-specific `APP_SECRET`, and the application and Keycloak connection settings. Serve the portal and Keycloak over HTTPS. The included Keycloak Compose configuration is for local development.

`scripts/start_production.sh` starts PHP-FPM. If the executable has a versioned name, set `PHP_FPM_BINARY`. Run Alembic before starting web processes and workers. [Symfony setup](front/README.md) [Keycloak setup](deploy/keycloak/README.md)
