// Pure helpers for laying out the days x periods grid.
import { facultyLabel } from "./format";
import type { BlockedSlot, CalendarInfo, GroupBlockedSlot, RoomOption, SessionEditPayload, TimetableEntry } from "./types";

export type GridView = "group" | "faculty" | "room";

/** Stable faculty identifier: employee ID (older runs: the name). */
export const facultyKey = (entry: TimetableEntry) => entry.faculty_code || entry.faculty;

/** Faculty name with designation, e.g. "Dr A (Asst. Prof.)". */
export const entryFacultyLabel = (entry: TimetableEntry) => facultyLabel(entry.faculty, entry.faculty_designation);

export interface EntityOption {
  value: string;
  label: string;
}

/** Group codes whose students overlap with ``code``: itself, ancestors and descendants. */
export function relatedGroups(code: string, parents: Record<string, string | null>): Set<string> {
  const related = new Set([code]);

  let current = parents[code];
  while (current && !related.has(current)) {
    related.add(current);
    current = parents[current];
  }

  for (const other of Object.keys(parents)) {
    let ancestor = parents[other];
    const seen = new Set<string>();
    while (ancestor && !seen.has(ancestor)) {
      if (ancestor === code) {
        related.add(other);
        break;
      }
      seen.add(ancestor);
      ancestor = parents[ancestor];
    }
  }

  return related;
}

export function entriesFor(
  entries: TimetableEntry[],
  view: GridView,
  entity: string,
  parents: Record<string, string | null>,
): TimetableEntry[] {
  if (view === "group") {
    const related = relatedGroups(entity, parents);
    return entries.filter((entry) => related.has(entry.group_code));
  }
  if (view === "faculty") return entries.filter((entry) => facultyKey(entry) === entity);
  return entries.filter((entry) => entry.room === entity);
}

export function entityOptions(
  entries: TimetableEntry[],
  parents: Record<string, string | null>,
): Record<GridView, EntityOption[]> {
  const plain = (values: Iterable<string>) =>
    [...new Set(values)].sort((a, b) => a.localeCompare(b)).map((value) => ({ value, label: value }));

  const groupNames = new Map(entries.map((entry) => [entry.group_code, entry.group_name]));
  const faculty = new Map<string, EntityOption>();
  for (const entry of entries) {
    const key = facultyKey(entry);
    if (!faculty.has(key)) {
      const label = entryFacultyLabel(entry);
      faculty.set(key, { value: key, label: entry.faculty_code ? `${label} · ${entry.faculty_code}` : label });
    }
  }

  return {
    group: plain([...Object.keys(parents), ...entries.map((entry) => entry.group_code)]).map((option) => ({
      value: option.value,
      label: groupNames.get(option.value) ? `${option.value} · ${groupNames.get(option.value)}` : option.value,
    })),
    faculty: [...faculty.values()].sort((a, b) => a.label.localeCompare(b.label)),
    room: plain(entries.flatMap((entry) => (entry.room ? [entry.room] : []))),
  };
}

/**
 * Blocked slots of one grid: the global ones plus, in the group view, the
 * blocks of every overlapping group (ancestors and batches), as the solver
 * applies them. A block from another group is labelled with its code.
 */
export function blockedFor(
  view: GridView,
  entity: string,
  parents: Record<string, string | null>,
  global: BlockedSlot[],
  groupSlots: GroupBlockedSlot[] = [],
): BlockedSlot[] {
  if (view !== "group" || !groupSlots.length) return global;
  const related = relatedGroups(entity, parents);
  const result = [...global];
  for (const slot of groupSlots) {
    if (!related.has(slot.group_code)) continue;
    if (result.some((other) => other.day === slot.day && other.period === slot.period)) continue;
    const label = slot.label || "Blocked";
    result.push({
      day: slot.day,
      period: slot.period,
      label: slot.group_code === entity ? label : `${label} (${slot.group_code})`,
    });
  }
  return result;
}

/**
 * Overlays queued-but-unsaved edits onto a run's entries for live preview,
 * without touching the server. ``edit.room``/``edit.faculty_code`` carry the
 * room/faculty *code* (what the API expects); ``rooms`` resolves a room code
 * back to its display name for the grid, matching how entries are rendered
 * elsewhere. ``faculty_code`` of ``null`` means "leave faculty unchanged".
 */
export function applyPendingEdits(
  entries: TimetableEntry[],
  pendingEdits: Record<string, SessionEditPayload>,
  rooms: RoomOption[],
): TimetableEntry[] {
  if (!Object.keys(pendingEdits).length) return entries;
  const roomNameByCode = new Map(rooms.map((item) => [item.code, item.name]));
  return entries.map((entry) => {
    const edit = pendingEdits[entry.session_id];
    if (!edit) return entry;
    const duration = entry.end_period - entry.start_period;
    return {
      ...entry,
      day: edit.day,
      start_period: edit.start_period,
      end_period: edit.start_period + duration,
      room: edit.room ? (roomNameByCode.get(edit.room) ?? edit.room) : null,
      faculty_code: edit.faculty_code ?? entry.faculty_code,
    };
  });
}

export type GridCell =
  | { kind: "sessions"; period: number; span: number; entries: TimetableEntry[] }
  | { kind: "blocked"; period: number; label: string }
  | { kind: "lunch" };

const covering = (entries: TimetableEntry[], day: string, period: number) =>
  entries.filter((entry) => entry.day === day && entry.start_period <= period && entry.end_period >= period);

const idsOf = (entries: TimetableEntry[]) =>
  entries
    .map((entry) => entry.session_id)
    .sort()
    .join("|");

/**
 * Cells for one day row. Consecutive periods holding the same sessions are
 * merged (e.g. a two-period lab) unless lunch falls between them.
 */
export function dayCells(
  entries: TimetableEntry[],
  day: string,
  calendar: CalendarInfo,
  blocked: { day: string; period: number; label: string }[],
): GridCell[] {
  const periods = calendar.periods.map((period) => period.number);
  const lunch = calendar.lunch_after_period;
  const cells: GridCell[] = [];

  let index = 0;
  while (index < periods.length) {
    const period = periods[index];
    const here = covering(entries, day, period);
    let span = 1;

    if (here.length) {
      while (index + span < periods.length && period + span - 1 !== lunch) {
        if (idsOf(covering(entries, day, period + span)) !== idsOf(here)) break;
        span += 1;
      }
    }

    const block = blocked.find((slot) => slot.day === day && slot.period === period);
    if (!here.length && block) cells.push({ kind: "blocked", period, label: block.label || "Blocked" });
    else cells.push({ kind: "sessions", period, span, entries: here });

    if (period + span - 1 === lunch) cells.push({ kind: "lunch" });
    index += span;
  }

  return cells;
}
