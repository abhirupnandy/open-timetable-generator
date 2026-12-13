#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_dir/front"
export APP_ENV=prod APP_DEBUG=0

case "${1:-}" in
  worker)
    exec php bin/console app:timetable:work
    ;;
  check)
    exec php bin/console lint:container
    ;;
  *)
    fpm_binary="${PHP_FPM_BINARY:-php-fpm}"
    exec "$fpm_binary" --nodaemonize
    ;;
esac
