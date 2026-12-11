"""Student-population helpers for academic-group hierarchy and memberships.

A *leaf group* is an academic group with no child groups. Each leaf
represents a set of students that is never split further. A session for
group ``G`` is attended by every leaf that is ``G`` or a descendant of
``G``. The hierarchy implies that a parent group conflicts with each of its batches.
Explicit student memberships also allow conflicts between distinct branches.

Groups inherit the explicit memberships of their descendants.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.timetable import TimetableInput


class GroupHierarchy:
    """Precomputed ancestor / leaf information for academic groups."""

    def __init__(
        self,
        parent_ids: dict[int, int | None] | None,
        group_ids: Iterable[int] = (),
        *,
        student_ids: dict[int, tuple[int, ...]] | None = None,
        joint_group_members: dict[int, tuple[int, ...]] | None = None,
    ) -> None:
        self._parent_ids: dict[int, int | None] = dict(parent_ids or {})
        self._joint_members = joint_group_members or {}

        for group_id in group_ids:
            self._parent_ids.setdefault(group_id, None)

        self._children: dict[int, list[int]] = {group_id: [] for group_id in self._parent_ids}

        for group_id, parent_id in tuple(self._parent_ids.items()):
            if parent_id is not None:
                self._children.setdefault(parent_id, []).append(group_id)
                self._parent_ids.setdefault(parent_id, None)

        self._ancestors: dict[int, frozenset[int]] = {}
        self._leaves: dict[int, tuple[int, ...]] = {}
        students_by_group: dict[int, set[int]] = {}
        for group_id, ids in (student_ids or {}).items():
            for ancestor_id in self.ancestors_or_self(group_id):
                students_by_group.setdefault(ancestor_id, set()).update(ids)
        for group_id, members in self._joint_members.items():
            students_by_group.setdefault(group_id, set()).update(
                student_id
                for member in members
                for student_id in students_by_group.get(member, ())
            )
        self._students = {
            group_id: frozenset(ids) for group_id, ids in students_by_group.items()
        }

    @classmethod
    def from_input(cls, timetable_input: TimetableInput) -> GroupHierarchy:
        return cls(
            timetable_input.academic_group_parent_ids,
            (session.academic_group_id for session in timetable_input.sessions),
            student_ids=timetable_input.academic_group_student_ids,
            joint_group_members=timetable_input.joint_group_members,
        )

    def students_of(self, group_id: int) -> frozenset[int]:
        """Return direct and inherited student IDs for a group."""
        return self._students.get(group_id, frozenset())

    # -- basic relations ----------------------------------------------------

    @property
    def group_ids(self) -> tuple[int, ...]:
        return tuple(sorted(self._parent_ids))

    def parent(self, group_id: int) -> int | None:
        return self._parent_ids.get(group_id)

    def children(self, group_id: int) -> tuple[int, ...]:
        return tuple(sorted(self._children.get(group_id, ())))

    def ancestors_or_self(self, group_id: int) -> frozenset[int]:
        cached = self._ancestors.get(group_id)

        if cached is not None:
            return cached

        seen: list[int] = []
        current: int | None = group_id

        while current is not None:
            if current in seen:
                raise ValueError("Academic group hierarchy contains a cycle")
            seen.append(current)
            current = self._parent_ids.get(current)

        result = frozenset(seen)
        self._ancestors[group_id] = result
        return result

    def leaves_of(self, group_id: int) -> tuple[int, ...]:
        """Return the leaf groups that are ``group_id`` or its descendants."""

        cached = self._leaves.get(group_id)

        if cached is not None:
            return cached

        members = self._joint_members.get(group_id)
        if members is not None:
            result = tuple(sorted({leaf for member in members for leaf in self.leaves_of(member)}))
            self._leaves[group_id] = result
            return result

        leaves: list[int] = []
        stack = [group_id]
        visited: set[int] = set()

        while stack:
            current = stack.pop()

            if current in visited:
                raise ValueError("Academic group hierarchy contains a cycle")
            visited.add(current)

            children = self._children.get(current, ())

            if children:
                stack.extend(children)
            else:
                leaves.append(current)

        result = tuple(sorted(leaves))
        self._leaves[group_id] = result
        return result

    def all_leaves(self) -> tuple[int, ...]:
        return tuple(
            sorted(
                group_id for group_id in self._parent_ids
                if not self._children.get(group_id) and group_id not in self._joint_members
            )
        )

    def populations_overlap(self, first_group_id: int, second_group_id: int) -> bool:
        """Return whether two groups share any students."""

        if first_group_id == second_group_id:
            return True

        return (
            first_group_id in self.ancestors_or_self(second_group_id)
            or second_group_id in self.ancestors_or_self(first_group_id)
            or (
                (first_group_id in self._joint_members or second_group_id in self._joint_members)
                and not set(self.leaves_of(first_group_id)).isdisjoint(
                    self.leaves_of(second_group_id)
                )
            )
            or not self.students_of(first_group_id).isdisjoint(self.students_of(second_group_id))
        )


def populations_overlap(
    first_group_id: int,
    second_group_id: int,
    parent_ids: dict[int, int | None] | None,
) -> bool:
    """Convenience wrapper around :meth:`GroupHierarchy.populations_overlap`."""

    if first_group_id == second_group_id:
        return True

    if not parent_ids:
        return False

    return GroupHierarchy(parent_ids).populations_overlap(first_group_id, second_group_id)
