import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../lib/api";
import type { ImportResult } from "../lib/types";

interface Props {
  onResult: (result: ImportResult) => void;
}

export function StudentRosterImport({ onResult }: Props) {
  const [target, setTarget] = useState<"existing" | "new">("existing");
  const [groupType, setGroupType] = useState("GROUP");
  const [courseId, setCourseId] = useState("");
  const [parentId, setParentId] = useState("");
  const [file, setFile] = useState<File>();
  const groups = useQuery({ queryKey: ["resource", "/groups"], queryFn: () => api.list("/groups") });
  const courses = useQuery({
    queryKey: ["resource", "/courses"],
    queryFn: () => api.list("/courses"),
    enabled: target === "new",
  });
  const activeGroups = (groups.data ?? []).filter((group) => group.is_active);
  const upload = useMutation({
    mutationFn: api.importStudentRoster,
    onSuccess: onResult,
    onError: (error: Error) => onResult({
      ok: false,
      counts: {},
      issues: [{ sheet: "(upload)", row: null, column: null, message: error.message }],
    }),
  });

  return (
    <section className="card">
      <h2>Import a student roster</h2>
      <p className="muted">
        Fill in the enrollment number and name for each student. Keep enrollment numbers as text in Excel
        to preserve leading zeros. Reuse the same number when a student belongs to multiple groups.
      </p>
      <a className="button" href={api.studentRosterTemplateUrl} download>Download roster template</a>
      <form onSubmit={(event) => {
        event.preventDefault();
        if (!file) return;
        const form = new FormData(event.currentTarget);
        form.set("workbook", file);
        upload.mutate(form);
      }}>
        <label className="field">
          <span>Import into</span>
          <select value={target} onChange={(event) => setTarget(event.target.value === "new" ? "new" : "existing")}>
            <option value="existing">An existing group or batch</option>
            <option value="new">A new group or batch</option>
          </select>
        </label>
        {target === "existing" ? (
          <label className="field">
            <span>Group or batch</span>
            <select name="group_id" defaultValue="" required>
              <option value="">Select a group or batch</option>
              {activeGroups.map((group) => (
                <option key={group.id} value={group.id}>{String(group.code)} · {String(group.name)}</option>
              ))}
            </select>
          </label>
        ) : (
          <>
            <label className="field">
              <span>Course</span>
              <select name="course_id" value={courseId} onChange={(event) => {
                setCourseId(event.target.value);
                setParentId("");
              }} required>
                <option value="">Select a course</option>
                {(courses.data ?? []).filter((course) => course.is_active).map((course) => (
                  <option key={course.id} value={course.id}>{String(course.code)} · {String(course.name)}</option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Type</span>
              <select name="group_type" value={groupType} onChange={(event) => setGroupType(event.target.value)}>
                <option value="GROUP">Group</option>
                <option value="BATCH">Batch</option>
              </select>
            </label>
            <label className="field">
              <span>Group or batch code</span>
              <input name="code" maxLength={50} required />
            </label>
            <label className="field">
              <span>Group or batch name</span>
              <input name="name" maxLength={150} required />
            </label>
            <label className="field">
              <span>Parent group{groupType === "GROUP" ? " (optional)" : ""}</span>
              <select name="parent_group_id" value={parentId} onChange={(event) => setParentId(event.target.value)}
                required={groupType === "BATCH"}>
                <option value="">Select a parent group</option>
                {activeGroups.filter((group) => String(group.course_id) === courseId).map((group) => (
                  <option key={group.id} value={group.id}>{String(group.code)} · {String(group.name)}</option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Planned group size (optional)</span>
              <input type="number" name="capacity" min={1} max={2147483647} />
            </label>
          </>
        )}
        {(groups.isError || courses.isError) && <p role="alert">Could not load groups or courses.</p>}
        <label className="field">
          <span>Student email domain</span>
          <input name="email_domain" placeholder="university.edu" maxLength={253} required />
          <small className="muted">Addresses use enrollment_number@domain.</small>
        </label>
        <label className="field">
          <span>Student roster workbook</span>
          <input type="file" accept=".xlsx" onChange={(event) => setFile(event.target.files?.[0])} />
        </label>
        {target === "existing" && (
          <label>
            <input type="checkbox" name="replace" />
            {" "}Replace this group's direct roster
          </label>
        )}
        <div className="toolbar">
          <button type="submit" className="button primary" disabled={!file || upload.isPending}>
            {upload.isPending ? "Importing students…" : "Import students"}
          </button>
        </div>
      </form>
    </section>
  );
}
