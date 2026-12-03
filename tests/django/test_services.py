import os

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()

from timetable.services import build_timetable_input_from_django  # noqa: E402


def test_django_solver_adapter_returns_domain_input():
    result = build_timetable_input_from_django()
    assert result.days
    assert result.periods_per_day > 0
    assert isinstance(result.sessions, tuple)
