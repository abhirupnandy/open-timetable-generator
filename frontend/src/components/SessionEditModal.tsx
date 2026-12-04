import { useState } from "react";

import { humanize } from "../lib/format";
import type { CalendarInfo, FacultyOption, RoomOption, SessionEditPayload, TimetableEntry } from "../lib/types";
import { Dialog } from "./Dialog";

interface SessionEditModalProps {
  entry: TimetableEntry;
  initial?: SessionEditPayload;
  calendar: CalendarInfo;
  rooms: RoomOption[];
  faculty: FacultyOption[];
  onSave: (edit: SessionEditPayload) => void;
  onClose: () => void;
}

export function SessionEditModal({ entry, initial, calendar, rooms, faculty, onSave, onClose }: SessionEditModalProps) {
  const duration = entry.end_period - entry.start_period + 1;
  const [day, setDay] = useState(initial?.day ?? entry.day);
  const [startPeriod, setStartPeriod] = useState(initial?.start_period ?? entry.start_period);
  const roomValue = initial ? initial.room : entry.room;
  const matchingRooms = rooms.filter((item) => item.name === roomValue);
  const existingCode = rooms.find((item) => item.code === roomValue)?.code;
  const [roomCode, setRoomCode] = useState(
    existingCode ?? (matchingRooms.length === 1 ? matchingRooms[0].code : ""),
  );
  const [facultyCode, setFacultyCode] = useState<string | null>(initial?.faculty_code ?? entry.faculty_code ?? null);

  const validStartPeriods = calendar.periods
    .map((period) => period.number)
    .filter((number) => number + duration - 1 <= calendar.periods.length);

  const submit = () => {
    onSave({
      session_id: entry.session_id,
      day,
      start_period: startPeriod,
      room: roomCode || null,
      faculty_code: facultyCode,
    });
    onClose();
  };

  return (
    <Dialog
      open
      onClose={onClose}
      title={`Edit ${entry.subject} · ${entry.group_code}`}
      onSubmit={submit}
      small
      footer={
        <>
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="button primary">
            Queue change
          </button>
        </>
      }
    >
      <label className="field">
        <span>Day</span>
        <select value={day} onChange={(event) => setDay(event.target.value)}>
          {calendar.days.map((item) => (
            <option key={item} value={item}>
              {humanize(item)}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Start period</span>
        <select value={startPeriod} onChange={(event) => setStartPeriod(Number(event.target.value))}>
          {validStartPeriods.map((number) => (
            <option key={number} value={number}>
              P{number}
              {duration > 1 ? `–P${number + duration - 1}` : ""}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Room</span>
        <select value={roomCode} onChange={(event) => setRoomCode(event.target.value)}>
          <option value="">Online / no room</option>
          {rooms.map((item) => (
            <option key={item.code} value={item.code}>
              {item.name} ({item.code})
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Faculty</span>
        <select value={facultyCode ?? ""} onChange={(event) => setFacultyCode(event.target.value || null)}>
          <option value="">Unchanged</option>
          {faculty.map((item) => (
            <option key={item.code} value={item.code}>
              {item.name} ({item.code})
            </option>
          ))}
        </select>
      </label>
    </Dialog>
  );
}
