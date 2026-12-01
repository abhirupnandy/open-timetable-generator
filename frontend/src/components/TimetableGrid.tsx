import { humanize, hue } from "../lib/format";
import { dayCells, entryFacultyLabel, type GridView } from "../lib/timetable";
import type { BlockedSlot, CalendarInfo, TimetableEntry } from "../lib/types";

function SessionCard({
  entry,
  view,
  onEdit,
}: {
  entry: TimetableEntry;
  view: GridView;
  onEdit?: (entry: TimetableEntry) => void;
}) {
  const meta = [
    view !== "group" ? entry.group_code : null,
    view !== "faculty" ? entryFacultyLabel(entry) : null,
    view !== "room" ? entry.room ?? "Online" : null,
  ].filter(Boolean);

  const title = `${entry.subject} · ${entry.group_code} · ${entryFacultyLabel(entry)} · ${entry.room ?? "Online"}`;

  return (
    <div
      className={`session${onEdit ? " session-editable" : ""}`}
      style={{ "--hue": hue(entry.subject) } as React.CSSProperties}
      title={onEdit ? `${title} (click to edit)` : title}
      role={onEdit ? "button" : undefined}
      tabIndex={onEdit ? 0 : undefined}
      onClick={onEdit ? () => onEdit(entry) : undefined}
      onKeyDown={
        onEdit
          ? (event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onEdit(entry);
              }
            }
          : undefined
      }
    >
      <div className="s-title">{entry.subject}</div>
      <div className="s-meta">{meta.join(" · ")}</div>
    </div>
  );
}

interface GridProps {
  entries: TimetableEntry[];
  calendar: CalendarInfo;
  view: GridView;
  blocked: BlockedSlot[];
  onEditSession?: (entry: TimetableEntry) => void;
}

export function TimetableGrid({ entries, calendar, view, blocked, onEditSession }: GridProps) {
  const lunch = calendar.lunch_after_period;

  return (
    <div className="tt-wrap">
      <table className="tt">
        <thead>
          <tr>
            <th className="day" />
            {calendar.periods.map((period) => [
              <th key={period.number} scope="col">
                P{period.number}
                {period.start && (
                  <small>
                    {period.start}–{period.end}
                  </small>
                )}
              </th>,
              period.number === lunch ? <th key="lunch" className="lunch" title="Lunch" /> : null,
            ])}
          </tr>
        </thead>
        <tbody>
          {calendar.days.map((day) => (
            <tr key={day}>
              <th className="day" scope="row">
                {humanize(day)}
              </th>
              {dayCells(entries, day, calendar, blocked).map((cell) => {
                if (cell.kind === "lunch") return <td key="lunch" className="lunch" />;
                if (cell.kind === "blocked") {
                  return (
                    <td key={cell.period} className="blocked">
                      {cell.label}
                    </td>
                  );
                }
                return (
                  <td key={cell.period} colSpan={cell.span}>
                    {cell.entries.map((entry) => (
                      <SessionCard key={entry.session_id} entry={entry} view={view} onEdit={onEditSession} />
                    ))}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
