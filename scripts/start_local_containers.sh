#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
docker info --format '{{.ServerVersion}}' >/dev/null
docker compose version >/dev/null

# A missing environment file is safe to initialize only on a fresh database.
if [[ ! -s .env.postgres ]] && (docker container inspect open-timetable-postgres >/dev/null 2>&1 ||
    docker volume inspect open-timetable-postgres18 >/dev/null 2>&1); then
    printf '%s\n' 'Restore .env.postgres with the credentials for the existing timetable database.' >&2
    exit 1
fi
if [[ ! -s deploy/keycloak/.env.keycloak ]] && (docker container inspect open-timetable-keycloak-database-1 >/dev/null 2>&1 ||
    docker volume inspect open-timetable-keycloak_database >/dev/null 2>&1); then
    printf '%s\n' 'Restore deploy/keycloak/.env.keycloak with the credentials for the existing Keycloak database.' >&2
    exit 1
fi

python3 - <<'PY'
import os
from pathlib import Path
from secrets import token_hex
from urllib.parse import quote


def configure(path: str, defaults: dict[str, str]) -> dict[str, str]:
    file = Path(path)
    current = {}
    if file.exists():
        for line in file.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and not key.strip().startswith("#"):
                current[key.strip()] = value.strip().strip('"').strip("'")
    missing = {key: value for key, value in defaults.items() if key not in current}
    if missing:
        with file.open("a", encoding="utf-8") as output:
            if output.tell():
                output.write("\n")
            output.writelines(f"{key}={value}\n" for key, value in missing.items())
    return missing | current


os.umask(0o077)
postgres = configure(".env.postgres", {
    "POSTGRES_USER": "timetable",
    "POSTGRES_DB": "timetable",
    "POSTGRES_PASSWORD": token_hex(24),
})
keycloak = configure("deploy/keycloak/.env.keycloak", {
    "KEYCLOAK_ADMIN_USERNAME": "keycloak-admin",
    "KEYCLOAK_ADMIN_PASSWORD": token_hex(24),
    "KEYCLOAK_DB_PASSWORD": token_hex(24),
    "KEYCLOAK_CLIENT_SECRET": token_hex(32),
})
if any(not postgres[key] for key in ("POSTGRES_USER", "POSTGRES_DB", "POSTGRES_PASSWORD")) or any(not keycloak[key] for key in (
    "KEYCLOAK_ADMIN_PASSWORD", "KEYCLOAK_DB_PASSWORD", "KEYCLOAK_CLIENT_SECRET",
)):
    raise SystemExit("Fill in the empty credentials in the private container environment files.")
db_user = quote(postgres["POSTGRES_USER"], safe="")
db_password = quote(postgres["POSTGRES_PASSWORD"], safe="")
db_name = quote(postgres["POSTGRES_DB"], safe="")
database_url = f"postgresql://{db_user}:{db_password}@127.0.0.1:5432/{db_name}"
settings = configure(".env", {"DATABASE_URL": database_url})
configure("front/.env.local", {
    "APP_SECRET": token_hex(32),
    "DATABASE_URL": settings["DATABASE_URL"],
    "KEYCLOAK_ISSUER": "http://127.0.0.1:8082/realms/open-timetable",
    "KEYCLOAK_CLIENT_SECRET": keycloak["KEYCLOAK_CLIENT_SECRET"],
    "KEYCLOAK_PASSWORD_FORM": "1",
})
PY

if docker container inspect portainer >/dev/null 2>&1; then
    docker start portainer
else
    docker run -d --name portainer --restart unless-stopped \
        -p 127.0.0.1:9444:9443 \
        -v /var/run/docker.sock:/var/run/docker.sock \
        -v portainer_data:/data \
        portainer/portainer-ce:lts
fi

docker compose --env-file deploy/keycloak/.env.keycloak -f deploy/keycloak/compose.yaml \
    up -d --no-recreate --wait --wait-timeout 120

if docker container inspect open-timetable-postgres >/dev/null 2>&1; then
    docker start open-timetable-postgres
else
    docker run -d --name open-timetable-postgres --restart unless-stopped \
        --env-file .env.postgres -p 127.0.0.1:5432:5432 \
        -v open-timetable-postgres18:/var/lib/postgresql postgres:18
fi

for _ in {1..60}; do
    if docker exec open-timetable-postgres sh -c 'pg_isready -q -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' &&
        curl -fsS --max-time 3 http://127.0.0.1:8082/realms/open-timetable/.well-known/openid-configuration >/dev/null 2>&1; then
        printf '%s\n' 'Timetable PostgreSQL and Keycloak are ready.'
        exit 0
    fi
    sleep 2
done

printf '%s\n' 'The local services did not become ready. Check the container logs.' >&2
exit 1
