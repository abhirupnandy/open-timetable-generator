import subprocess
import sys


def test_worker_runtime_does_not_eagerly_import_fastapi_routes():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import app.worker_runtime; "
                "assert 'app.api.v1.timetable' not in sys.modules"
            ),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
