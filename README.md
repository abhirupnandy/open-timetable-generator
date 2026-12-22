# Open Timetable Generator

Symfony serves the scheduling portal and API. The timetable PostgreSQL database stores scheduling data, linked account profiles, and runs. Keycloak handles sign-in, issues JWTs, and stores credentials and permissions in its own PostgreSQL database. Portainer shows the containers and their logs. Symfony runs the OR-Tools solver in a local Python worker.

## Local setup on Ubuntu and Fedora

Run the project commands from the repository root. The Docker services bind to loopback so you can use the browser on the same machine.

### 1. Install Docker and tmux

On Fedora with DNF5, add Docker’s repository and install the engine and Compose plugin:

```bash
sudo dnf install -y dnf5-plugins tmux curl python3 git
sudo dnf config-manager addrepo --from-repofile https://download.docker.com/linux/fedora/docker-ce.repo
sudo dnf install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker run --rm hello-world
docker compose version
```

On Ubuntu 24.04 or 26.04, install Docker Engine from Docker’s APT repository:

```bash
sudo apt update
sudo apt install -y ca-certificates curl gnupg tmux python3 git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker run --rm hello-world
docker compose version
```

If Docker is already installed, run the verification commands and move on. See the official [Fedora Docker guide](https://docs.docker.com/engine/install/fedora/) or [Ubuntu Docker guide](https://docs.docker.com/engine/install/ubuntu/) for other supported releases and architectures.

The commands below use Docker as your normal user. If `docker info` reports a socket permission error and you want your user to administer this Docker host, add it to the `docker` group. Sign out and back in before opening tmux so the session picks up the new group membership. The group grants root-equivalent access to the host. [Docker post-installation guide](https://docs.docker.com/engine/install/linux-postinstall/)

```bash
sudo usermod -aG docker "$USER"
```

After signing back in, verify Docker and tmux:

```bash
docker info >/dev/null
tmux -V
```

### 2. Open a tmux session

From the directory containing your checkout:

```bash
cd open-timetable-generator
tmux new-session -A -s timetable
```

Run the rest of the setup in this tmux window. Press `Ctrl-b d` to detach and use `tmux attach -t timetable` to return.

### 3. Start Portainer, Keycloak, and PostgreSQL

```bash
bash scripts/start_local_containers.sh
docker ps --format 'table {{.Names}}	{{.Status}}	{{.Ports}}'
```

The script starts Portainer, the Keycloak Compose stack with its dedicated PostgreSQL database, and the separate timetable PostgreSQL container. It reuses the existing named containers and volumes and preserves values in the local environment files. On a fresh checkout it generates credentials in `.env.postgres` and `deploy/keycloak/.env.keycloak`, then prepares `.env` for Alembic and `front/.env.local` for Symfony. Keep those files private.

| Service | Container | Local address |
| --- | --- | --- |
| Portainer CE | `portainer` | [Portainer](https://127.0.0.1:9444/) |
| Keycloak | `open-timetable-keycloak-keycloak-1` | [Keycloak Admin Console](http://127.0.0.1:8082/admin/master/console/) |
| Keycloak PostgreSQL | `open-timetable-keycloak-database-1` | Keycloak’s private Docker network, database `keycloak` |
| Timetable PostgreSQL | `open-timetable-postgres` | `127.0.0.1:5432`, database `timetable` |
| Symfony | Runs on the host in step 7 | [Timetable portal](http://127.0.0.1:8080/login) |

Portainer uses the local Docker socket to inspect and control containers. Its HTTPS endpoint uses a self-signed certificate on a fresh install. [Portainer CE installation guide](https://docs.portainer.io/start/install-ce/server/docker/linux)

### 4. Migrate and check the databases

Install uv if it is missing, then install the Python environment and apply the timetable migrations. The solver uses Python 3.14. [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/)

```bash
# Run these two lines only if uv is missing.
curl -fsSL https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"

uv sync --locked
uv run --locked --env-file .env alembic upgrade head
uv run --locked --env-file .env alembic current
```

Keycloak applies its own PostgreSQL schema migrations when it starts. The container startup script waits for both timetable PostgreSQL and the Keycloak realm endpoint. Keycloak’s data is managed by Keycloak, and Alembic uses the timetable connection in `.env`.

Use these checks from the same tmux window:

```bash
docker exec open-timetable-postgres \
  psql -U timetable -d timetable -c 'SELECT version_num FROM alembic_version;'

docker exec open-timetable-keycloak-database-1 \
  psql -U keycloak -d keycloak -c 'SELECT name FROM realm ORDER BY name;'

curl -fsS http://127.0.0.1:8082/realms/open-timetable/.well-known/openid-configuration >/dev/null
```

### 5. Open the admin consoles

```bash
xdg-open https://127.0.0.1:9444/
xdg-open http://127.0.0.1:8082/admin/master/console/
```

- **Portainer**. On first launch, create the Portainer administrator and select the **local** Docker environment. Under **Containers**, open **Logs** or **Console** for either database or Keycloak. If Portainer reports that initial setup timed out, run `docker restart portainer` and reopen it.
- **Keycloak**. Sign in to the `master` console with the username and password in your private `deploy/keycloak/.env.keycloak`. That file holds the generated bootstrap credentials on a fresh installation. Select **open-timetable** to inspect school, coordinator, faculty, and student accounts and groups. Keep the credential file in sync if you change the master administrator credentials.

### 6. Install Symfony dependencies and link the global administrator

Install PHP 8.4 or later with the PostgreSQL, Intl, GD, Zip, XML, and mbstring extensions, Composer, Node.js 22 or later, and npm.

On Fedora:

```bash
sudo dnf install -y php-cli php-fpm php-pgsql php-intl php-gd php-pecl-zip php-xml php-mbstring composer nodejs npm
php -v
node -v
composer --version
```

On Ubuntu 24.04, add the PHP package archive for PHP 8.4 and NodeSource for Node.js 22, then install the portal dependencies:

```bash
sudo apt update
sudo apt install -y software-properties-common ca-certificates curl gnupg
sudo add-apt-repository -y ppa:ondrej/php
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt update
sudo apt install -y php8.4-cli php8.4-fpm php8.4-pgsql php8.4-intl php8.4-gd \
  php8.4-zip php8.4-xml php8.4-mbstring composer nodejs
php -v
node -v
composer --version
```

Ubuntu 26.04 provides PHP 8.5 and Node.js 22 in its standard repositories. Install the matching packages with:

```bash
sudo apt update
sudo apt install -y php-cli php-fpm php-pgsql php-intl php-gd php-zip php-xml \
  php-mbstring composer nodejs npm
php -v
node -v
composer --version
```

Confirm PHP is at least 8.4 and Node.js is at least 22 before continuing. The PHP PPA currently targets earlier Ubuntu releases; use the distro packages on Ubuntu 26.04. [Ubuntu Docker installation](https://docs.docker.com/engine/install/ubuntu/) · [NodeSource Node.js installation](https://github.com/nodesource/distributions#installation-instructions) · [Ondřej PHP packages](https://launchpad.net/~ondrej/+archive/ubuntu/php)

Install the locked dependencies and build the portal assets:

```bash
composer install --working-dir=front
npm --prefix front ci
npm --prefix front run build
```

Configure the Keycloak clients, role groups, and provisioning permissions. This command writes the additional confidential client settings to `front/.env.local` and prints the current master administrator’s Keycloak user ID.

```bash
python3 deploy/keycloak/provision_groups.py
```

On a **fresh timetable database**, use the username and ID printed by that command to create the linked Symfony administrator. Run this profile creation once per administrator.

```bash
read -r -p 'Keycloak master username: ' timetable_admin_name
read -r -p 'Keycloak master user ID: ' timetable_admin_subject
php front/bin/console app:keycloak:link --create-global-admin \
  "$timetable_admin_name" "$timetable_admin_subject"
```

New schools created by the Symfony sample-data seeder get Keycloak school groups and permissions automatically. When you add schools through a scheduling workbook or need to configure an existing school, pass its school code to the provisioning command before creating its login accounts:

```bash
python3 deploy/keycloak/provision_groups.py --school SOAI
```

[Keycloak groups and account setup](deploy/keycloak/README.md)

### 7. Start Symfony and the worker in tmux

From the repository root inside the `timetable` session, start the portal and worker in separate windows:

```bash
tmux new-window -d -t timetable: -n portal -c "$PWD/front" \
  'php -d variables_order=EGPCS -d upload_max_filesize=20M -d post_max_size=22M -S 127.0.0.1:8080 -t public'
tmux new-window -d -t timetable: -n solver -c "$PWD/front" \
  'php bin/console app:timetable:work'
tmux list-windows -t timetable
xdg-open http://127.0.0.1:8080/login
```

If you use Symfony CLI, launch the portal window with the command below instead of starting a second web server. For large workbook uploads, configure PHP with `upload_max_filesize=20M` and `post_max_size=22M`. [Symfony CLI guide](https://symfony.com/doc/current/setup/symfony_cli.html)

```bash
tmux new-window -d -t timetable: -n portal -c "$PWD/front" \
  'symfony server:start --port=8080 --no-tls --no-workers'
```

If the portal or solver is already active, use its existing process. Check logs with `tmux select-window -t timetable:portal` or `tmux select-window -t timetable:solver`.

Sign in using your linked master Keycloak credentials. Open **Imports** to load the SoAI sample or seed a test dataset, then open **Generate** to launch a run. [Symfony portal guide](front/README.md)

### Stop and resume the local stack

Stop the portal and solver by pressing `Ctrl-c` in their tmux windows. Stop the Docker services with:

```bash
docker compose --env-file deploy/keycloak/.env.keycloak -f deploy/keycloak/compose.yaml stop
docker stop portainer open-timetable-postgres
```

The named Docker volumes preserve both databases and the Portainer configuration across stops. Run `bash scripts/start_local_containers.sh` to start the containers again. Use `docker logs open-timetable-keycloak-keycloak-1` and `docker logs open-timetable-postgres` to troubleshoot startup.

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
