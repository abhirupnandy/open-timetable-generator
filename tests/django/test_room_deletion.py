import os
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()

from django.test import Client  # noqa: E402

from app.data_io.workbook import build_workbook, workbook_bytes  # noqa: E402
from records.models import Room, RoomAllocation, School, SessionLock, Unavailability  # noqa: E402
from timetable.django_workbook import import_workbook_django  # noqa: E402


def test_room_deletion_checks_ownership_and_preserves_scheduling_dependencies(django_database):
    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    owner = School.objects.get(code="SOET")
    other = School.objects.get(code="SOM")
    locks = SessionLock.objects.exclude(room_id=None)
    available_rooms = Room.objects.filter(roomallocation__isnull=True).exclude(
        id__in=locks.values("room_id")
    )
    local = available_rooms.filter(school=owner).first()
    foreign = available_rooms.filter(school=other, is_shared=False).first()
    assert local and foreign
    stamp = datetime.now(UTC)
    booking = Unavailability.objects.create(
        resource_type="ROOM", resource_id=local.id, day="MONDAY", start_period=1,
        end_period=1, created_at=stamp, updated_at=stamp,
    )
    other_booking = Unavailability.objects.create(
        resource_type="FACULTY", resource_id=local.id, day="MONDAY", start_period=1,
        end_period=1, created_at=stamp, updated_at=stamp,
    )
    allocation = RoomAllocation.objects.create(
        room=foreign, school=owner, is_active=True, created_at=stamp, updated_at=stamp,
    )
    local_allocation = RoomAllocation.objects.create(
        room=local, school=other, is_active=True, created_at=stamp, updated_at=stamp,
    )
    lock = locks.first()
    assert lock
    client = Client()

    def remove(room_id):
        return client.delete(f"/api/v1/rooms/{room_id}")

    def remove_selected(*rooms):
        return client.post(
            "/api/v1/rooms/bulk-delete",
            {"ids": [room.id for room in rooms], "confirm": True},
            content_type="application/json",
        )

    with patch(
        "records.views._token_user",
        return_value=SimpleNamespace(role="COORDINATOR", school_id=owner.id),
    ):
        assert remove(local.id).status_code == 403

    with patch(
        "records.views._token_user", return_value=SimpleNamespace(role="ADMIN", school_id=owner.id)
    ):
        assert client.get(f"/api/v1/rooms/{foreign.id}").status_code == 200
        assert remove(foreign.id).status_code == 403
        assert remove_selected(local, foreign).status_code == 403
        assert remove(local.id).status_code == 409
        assert Room.objects.filter(id=local.id).exists()
        assert Unavailability.objects.filter(id=booking.id).exists()
        local_allocation.delete()
        assert remove(local.id).status_code == 204
        assert not Room.objects.filter(id=local.id).exists()
        assert not Unavailability.objects.filter(id=booking.id).exists()
        assert Unavailability.objects.filter(id=other_booking.id).exists()

    with patch(
        "records.views._token_user", return_value=SimpleNamespace(role="ADMIN", school_id=None)
    ):
        assert "session locks" in remove(lock.room_id).json()["detail"]
        assert remove(foreign.id).status_code == 409
        allocation.delete()
        Room.objects.filter(id=foreign.id).update(school_id=None)
        assert remove_selected(foreign, Room.objects.get(id=lock.room_id)).status_code == 409
        assert Room.objects.filter(id=foreign.id).exists()
        assert remove(foreign.id).status_code == 204
