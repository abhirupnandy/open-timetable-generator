import json
import shutil
import subprocess

import pytest

from app.core.timetable_config import ConfigStore, TimetableConfig
from app.export.symfony_settings import CONTRACT

ROOT = CONTRACT.parents[2]


@pytest.mark.skipif(
    not shutil.which("php") or not (ROOT / "front/vendor/autoload.php").is_file(),
    reason="The Symfony dependencies must be installed",
)
def test_symfony_saves_settings_python_can_read(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "front").mkdir()
    (tmp_path / "front/config").symlink_to(CONTRACT.parent)
    path = tmp_path / "config/timetable.json"
    python_store = ConfigStore(path)
    python_store.save(TimetableConfig())

    result = subprocess.run(
        [
            "php", "-r", r"""
                require 'vendor/autoload.php';
                $store = new App\Timetable\SettingsStore(
                    new Symfony\Component\Filesystem\Filesystem(), $argv[1]
                );
                $initial = $store->payload()->config;
                $version = hash('sha256', json_encode($initial, JSON_THROW_ON_ERROR));
                $initial->calendar->periods[0]->end = '08:00';
                try {
                    $store->save($initial, $version);
                    exit(2);
                } catch (Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException) {
                }
                $initial->calendar->periods[0]->end = '09:20';
                $initial->solver->max_time_seconds = 25;
                $store->save($initial, $version);
                try {
                    $store->save(null, $version);
                    exit(3);
                } catch (Symfony\Component\HttpKernel\Exception\ConflictHttpException) {
                }
                echo json_encode($store->payload(), JSON_THROW_ON_ERROR);
            """, str(tmp_path),
        ],
        cwd=ROOT / "front",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["config"] == python_store.load().model_dump(mode="json")
    assert payload["config"]["solver"]["max_time_seconds"] == 25
    assert payload["enabled_optional_hard_constraints"] == (
        python_store.load().enabled_optional_hard_constraints()
    )
