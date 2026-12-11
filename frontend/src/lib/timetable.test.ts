import { describe, expect, it } from "vitest";

import { runDetail } from "../test/fixtures";
import { applyPendingEdits, blockedFor, dayCells, entityOptions, entriesFor, relatedGroups } from "./timetable";
import type { SessionEditPayload } from "./types";

const { entries, calendar, group_parents: parents } = runDetail.result!;

describe("relatedGroups", () => {
  it("includes ancestors and descendants but not siblings", () => {
    expect([...relatedGroups("G1-B1", parents)].sort()).toEqual(["G1", "G1-B1"]);
    expect([...relatedGroups("G1", parents)].sort()).toEqual(["G1", "G1-B1", "G1-B2"]);
  });
});

describe("entriesFor", () => {
  it("shows parent sessions in a batch view", () => {
    const ids = entriesFor(entries, "group", "G1-B1", parents).map((entry) => entry.session_id);
    expect(ids).toEqual(["a:1:s:1", "a:2:s:1"]);
  });

  it("shows the joint class once in each participant's group view", () => {
    const joint = {
      ...entries[0],
      session_id: "joint",
      group_code: "JOINT",
      attending_group_codes: ["G1-B1", "G2"],
    };
    for (const code of ["JOINT", "G1", "G1-B1", "G2"]) {
      expect(entriesFor([joint], "group", code, parents)).toEqual([joint]);
    }
    expect(entriesFor([joint], "group", "G1-B2", parents)).toEqual([]);
    expect(entityOptions([joint], parents).group.map((option) => option.value)).toContain("G2");
  });

  it("filters by faculty and room", () => {
    expect(entriesFor(entries, "faculty", "Dr A", parents)).toHaveLength(2);
    expect(entriesFor(entries, "room", "LAB-1", parents)).toHaveLength(1);
  });

  it("lists entity options", () => {
    const options = entityOptions(entries, parents);
    expect(options.group.map((option) => option.value)).toEqual(["G1", "G1-B1", "G1-B2"]);
    expect(options.group[1].label).toBe("G1-B1 · Batch 1");
    expect(options.room.map((option) => option.value)).toEqual(["LAB-1", "LH-1"]);
  });

  it("keys faculty by employee ID and labels them with designation", () => {
    const sameName = [
      { ...entries[0], faculty: "A Rao", faculty_code: "F1", faculty_designation: "PROFESSOR" },
      { ...entries[1], faculty: "A Rao", faculty_code: "P9", faculty_designation: "PHD_SCHOLAR" },
    ];
    expect(entityOptions(sameName, parents).faculty).toEqual([
      { value: "P9", label: "A Rao (PhD Scholar) · P9" },
      { value: "F1", label: "A Rao (Prof.) · F1" },
    ]);
    expect(entriesFor(sameName, "faculty", "P9", parents).map((entry) => entry.session_id)).toEqual(["a:2:s:1"]);
  });
});

describe("dayCells", () => {
  const blocked = [{ day: "MONDAY", period: 4, label: "TREP" }];

  it("splits sessions at lunch and marks blocked slots", () => {
    const cells = dayCells(entries, "MONDAY", calendar, blocked);
    expect(cells.map((cell) => cell.kind)).toEqual(["sessions", "sessions", "lunch", "sessions", "blocked"]);
    // The P2-P3 lab is split by lunch rather than merged across it.
    expect(cells[1]).toMatchObject({ period: 2, span: 1 });
    expect(cells[3]).toMatchObject({ period: 3, span: 1 });
    expect(cells[4]).toMatchObject({ label: "TREP" });
  });

  it("merges consecutive periods of the same session", () => {
    const cells = dayCells(entries, "TUESDAY", calendar, blocked);
    expect(cells.map((cell) => (cell.kind === "sessions" ? cell.span : cell.kind))).toEqual([1, 1, "lunch", 2]);
  });
});

describe("applyPendingEdits", () => {
  it("returns the entries unchanged when there are no pending edits", () => {
    expect(applyPendingEdits(entries, {})).toBe(entries);
  });

  it("overlays a pending edit's day/period/room/faculty onto the matching entry", () => {
    const edit: SessionEditPayload = {
      session_id: "a:1:s:1",
      day: "TUESDAY",
      start_period: 3,
      room: "LAB-1",
      faculty_code: "F9",
    };

    const result = applyPendingEdits(entries, { "a:1:s:1": edit });
    const edited = result.find((entry) => entry.session_id === "a:1:s:1")!;

    expect(edited.day).toBe("TUESDAY");
    expect(edited.start_period).toBe(3);
    expect(edited.end_period).toBe(3); // 1-period session keeps its duration
    expect(edited.room).toBe("LAB-1");
    expect(edited.faculty_code).toBe("F9");

    // Untouched entries pass through unchanged.
    expect(result.find((entry) => entry.session_id === "a:2:s:1")).toBe(entries[1]);
  });

  it("clears the room and keeps the current faculty when the edit says so", () => {
    const edit: SessionEditPayload = {
      session_id: "a:2:s:1",
      day: "MONDAY",
      start_period: 2,
      room: null,
      faculty_code: null,
    };

    const edited = applyPendingEdits(entries, { "a:2:s:1": edit }).find(
      (entry) => entry.session_id === "a:2:s:1",
    )!;

    expect(edited.room).toBeNull();
    expect(edited.faculty_code).toBe(entries[1].faculty_code);
  });
});

describe("blockedFor", () => {
  const global = [{ day: "MONDAY", period: 4, label: "TREP" }];
  const groupSlots = [
    { group_code: "G1", day: "TUESDAY", period: 1, label: "Sports" },
    { group_code: "G1-B2", day: "WEDNESDAY", period: 2, label: "Seminar" },
    { group_code: "G1-B1", day: "MONDAY", period: 4, label: "Clash" },
  ];

  it("adds blocks of overlapping groups in the group view", () => {
    expect(blockedFor("group", "G1-B1", parents, global, groupSlots)).toEqual([
      ...global,
      { day: "TUESDAY", period: 1, label: "Sports (G1)" },
    ]);
    expect(blockedFor("group", "G1", parents, global, groupSlots).map((slot) => slot.label)).toEqual([
      "TREP",
      "Sports",
      "Seminar (G1-B2)",
    ]);
  });

  it("ignores group blocks in faculty and room views", () => {
    expect(blockedFor("faculty", "Dr A", parents, global, groupSlots)).toEqual(global);
  });
});
