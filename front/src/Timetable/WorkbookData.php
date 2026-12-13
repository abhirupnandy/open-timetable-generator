<?php

namespace App\Timetable;

use App\Security\PortalVoter;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\Exception\ConstraintViolationException;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\Security\Core\Authorization\AuthorizationCheckerInterface;

final readonly class WorkbookData
{
    private const ENTITIES = [
        'Schools' => ['schools', 'code', []],
        'Courses' => ['courses', 'code', ['school_code' => 'school_id']],
        'Faculty' => ['faculty', 'employee_id', ['school_code' => 'school_id']],
        'Rooms' => ['rooms', 'code', ['school_code' => 'school_id']],
        'Subjects' => ['subjects', 'code', ['school_code' => 'school_id']],
        'Groups' => ['academic_groups', 'code', ['course_code' => 'course_id', 'parent_group_code' => 'parent_group_id']],
    ];

    public function __construct(
        private Connection $db,
        private WorkbookFormat $format,
        private AuthorizationCheckerInterface $authorization,
    ) {
    }

    public function import(string $path): array
    {
        $this->requireAdmin();
        [$records, $issues] = $this->format->parse($path);

        return $issues ? ['ok' => false, 'issues' => $issues] : $this->save($records, true);
    }

    public function save(array $records, bool $replace, ?\Closure $synchronize = null): array
    {
        $this->requireAdmin();
        [$records, $issues] = $this->validate($records);
        if ($issues) {
            return ['ok' => false, 'issues' => $issues];
        }
        $rollback = null;
        try {
            $this->db->transactional(function () use ($records, $replace, $synchronize, &$rollback): void {
                $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [RecordCleanup::SCHEDULING_LOCK]);
                if ($this->db->fetchOne("SELECT 1 FROM timetable_runs WHERE status = 'running' LIMIT 1")) {
                    throw new \InvalidArgumentException('Finish or cancel the active timetable run before changing workbook data.');
                }
                $scopes = $replace ? $this->replace(array_column($records['Schools'], 'code')) : [];
                $ids = [];
                foreach (self::ENTITIES as $name => [$table, $key]) {
                    foreach ($records[$name] as $row) {
                        $values = $row;
                        unset($values['school_code'], $values['course_code'], $values['parent_group_code']);
                        if (isset($row['school_code'])) {
                            $values['school_id'] = $ids['Schools'][$row['school_code']];
                        }
                        if (isset($row['course_code'])) {
                            $values['course_id'] = $ids['Courses'][$row['course_code']];
                        }
                        $ids[$name][$row[$key]] = $this->insert($table, $values);
                    }
                }
                foreach ($scopes as $user => $code) {
                    $this->db->update('users', ['school_id' => $ids['Schools'][$code]], ['id' => $user]);
                }
                foreach ($records['Groups'] as $row) {
                    if ($row['parent_group_code'] !== null) {
                        $this->db->update('academic_groups', ['parent_group_id' => $ids['Groups'][$row['parent_group_code']]],
                            ['id' => $ids['Groups'][$row['code']]]);
                    }
                }
                $this->related($records, $ids);
                if ($synchronize !== null) {
                    $rollback = $synchronize(array_column($records['Schools'], 'code'));
                }
            });
            $rollback = null;
        } catch (\InvalidArgumentException $error) {
            return ['ok' => false, 'issues' => [WorkbookFormat::issue('Schools', null, 'code', $error->getMessage())]];
        } catch (ConstraintViolationException) {
            return ['ok' => false, 'issues' => [WorkbookFormat::issue('(database)', null, null,
                'A duplicate value or invalid relationship prevented the import. Check the workbook and existing data.')]];
        } finally {
            if ($rollback !== null) {
                $rollback();
            }
        }

        return ['ok' => true, 'counts' => array_map('count', $records), 'issues' => []];
    }

    private function validate(array $records): array
    {
        $issues = $keys = $seen = $facultyNames = $assignments = $profiles = $unique = [];
        $issue = static function (string $sheet, int $row, ?string $column, string $message) use (&$issues): void {
            $issues[] = WorkbookFormat::issue($sheet, $row, $column, $message);
        };
        $schema = $this->format->schema();
        foreach ($schema as $sheet => $spec) {
            $records[$sheet] ??= [];
            $defaults = array_column($spec['columns'], 'default', 'name');
            foreach ($records[$sheet] as $number => &$record) {
                $record += $defaults;
                $key = self::ENTITIES[$sheet][1] ?? null;
                if ($key !== null) {
                    $value = (string) $record[$key];
                    $lower = mb_strtolower($value);
                    if (isset($seen[$sheet][$lower])) {
                        $issue($sheet, $number, $key, 'Duplicate code or employee ID.');
                    }
                    $seen[$sheet][$lower] = true;
                    $keys[$sheet][$value] = $record;
                }
                if ($sheet === 'Faculty') {
                    $facultyNames[mb_strtolower($record['name'])][] = $record['employee_id'];
                    $email = mb_strtolower($record['email']);
                    if (isset($seen['email'][$email])) {
                        $issue($sheet, $number, 'email', 'Duplicate faculty email address.');
                    }
                    $seen['email'][$email] = true;
                }
            }
            unset($record);
        }

        foreach ($records as $sheet => &$rows) {
            foreach ($rows as $number => &$row) {
                $faculty = $row['faculty_employee_id'] ?? null;
                if ($faculty !== null && !isset($keys['Faculty'][$faculty])) {
                    $matches = $facultyNames[mb_strtolower($faculty)] ?? [];
                    if (count($matches) === 1) {
                        $row['faculty_employee_id'] = $matches[0];
                    } elseif ($matches) {
                        $issue($sheet, $number, 'faculty_employee_id', 'Use an employee ID for this ambiguous faculty name.');
                    }
                }
                foreach ($schema[$sheet]['columns'] as $column) {
                    $field = $column['name'];
                    if ($column['ref_sheet'] !== null && $row[$field] !== null
                        && !isset($keys[$column['ref_sheet']][$row[$field]])) {
                        $issue($sheet, $number, $field, 'Unknown code on the '.$column['ref_sheet'].' sheet.');
                    }
                }
                if ($sheet === 'Groups' && $row['parent_group_code'] !== null) {
                    $parent = $row['parent_group_code'];
                    $ancestors = [$row['code'] => true];
                    while (isset($keys['Groups'][$parent])) {
                        if (isset($ancestors[$parent]) || $keys['Groups'][$parent]['course_code'] !== $row['course_code']) {
                            $issue($sheet, $number, 'parent_group_code', 'Choose an acyclic parent hierarchy in the same course.');
                            break;
                        }
                        $ancestors[$parent] = true;
                        $parent = $keys['Groups'][$parent]['parent_group_code'];
                    }
                }
                if ($sheet === 'Assignments') {
                    $assignments[$row['subject_code']][$row['group_code']][] = $row;
                    if ($row['mode'] !== 'ONLINE' && $row['required_room_type'] === null) {
                        $issue($sheet, $number, 'required_room_type', 'Select a room type for in-person teaching.');
                    }
                    $course = $keys['Groups'][$row['group_code']]['course_code'] ?? '';
                    $owner = $keys['Subjects'][$row['subject_code']]['school_code'] ?? null;
                    if ($owner !== null && $owner !== ($keys['Courses'][$course]['school_code'] ?? null)) {
                        $issue($sheet, $number, 'subject_code', 'The subject must be shared or belong to the group’s school.');
                    }
                }
                if ($sheet === 'Unavailability' && ($row['end_period'] < $row['start_period']
                    || !isset($keys[$row['resource_type'] === 'FACULTY' ? 'Faculty' : 'Rooms'][$row['resource_code']]))) {
                    $issue($sheet, $number, null, 'Choose an existing resource and a period range in order.');
                }
                if ($sheet === 'RoomAllocations' && ($keys['Rooms'][$row['room_code']]['school_code'] ?? null) === $row['school_code']) {
                    $issue($sheet, $number, 'school_code', 'This room already belongs to that school.');
                }
                if ($sheet === 'StudentMemberships' && ($row['name'] !== null || $row['email'] !== null)) {
                    $student = $row['enrollment_number'];
                    $email = $row['email'] ?? '';
                    if ($row['name'] === null || !filter_var($email, FILTER_VALIDATE_EMAIL) || strstr($email, '@', true) !== $student) {
                        $issue($sheet, $number, 'email', 'Supply a name and an email whose local part is the enrollment number.');
                    }
                    $profile = [$row['name'], $email];
                    if (($profiles[$student] ?? $profile) !== $profile) {
                        $issue($sheet, $number, 'enrollment_number', 'The student profile differs across memberships.');
                    }
                    $profiles[$student] = $profile;
                }
                if ($sheet === 'SessionLocks') {
                    $matches = $assignments[$row['subject_code']][$row['group_code']] ?? [];
                    if ($row['faculty_employee_id'] !== null) {
                        $matches = array_values(array_filter($matches, static fn (array $assignment) => $assignment['faculty_employee_id'] === $row['faculty_employee_id']));
                    }
                    if (count($matches) !== 1 || $row['session_number'] > $matches[0]['sessions_per_week']) {
                        $issue($sheet, $number, 'session_number', 'Identify one assignment and a session number within its weekly count.');
                    } else {
                        $row['faculty_employee_id'] = $matches[0]['faculty_employee_id'];
                    }
                }
                $fields = match ($sheet) {
                    'StudentMemberships', 'RoomAllocations' => $schema[$sheet]['keys'] ?: ['room_code', 'school_code'],
                    'GroupBlockedSlots' => ['group_code', 'day', 'period'],
                    'SessionLocks' => ['subject_code', 'group_code', 'faculty_employee_id', 'session_number'],
                    default => [],
                };
                if ($fields) {
                    $recordKey = json_encode(array_intersect_key($row, array_flip($fields)), JSON_THROW_ON_ERROR);
                    if (isset($unique[$sheet][$recordKey])) {
                        $issue($sheet, $number, null, 'Duplicate record.');
                    }
                    $unique[$sheet][$recordKey] = true;
                }
            }
            unset($row);
        }

        return [$records, $issues];
    }

    private function replace(array $schools): array
    {
        $scopes = $this->db->fetchAllKeyValue('SELECT u.id, s.code FROM users u JOIN schools s ON s.id = u.school_id FOR UPDATE OF u');
        $missing = array_diff(array_unique($scopes), $schools);
        if ($missing) {
            throw new \InvalidArgumentException('Schools with login accounts must be retained: '.implode(', ', $missing));
        }
        $this->db->executeStatement('UPDATE users SET school_id = NULL WHERE school_id IS NOT NULL');
        foreach (['session_locks', 'group_blocked_slots', 'unavailability', 'teaching_assignments', 'students',
            'academic_groups', 'subjects', 'room_allocations', 'rooms', 'faculty', 'courses', 'schools'] as $table) {
            $this->db->executeStatement("DELETE FROM $table");
        }

        return $scopes;
    }

    private function related(array $records, array $ids): void
    {
        $students = $assignments = [];
        foreach ($records['StudentMemberships'] as $row) {
            $number = $row['enrollment_number'];
            $students[$number] ??= $this->insert('students', array_intersect_key($row, array_flip(['enrollment_number', 'name', 'email'])), false);
            if ($row['name'] !== null) {
                $this->db->update('students', ['name' => $row['name'], 'email' => $row['email']], ['id' => $students[$number]]);
            }
            $this->insert('student_group_memberships', ['student_id' => $students[$number], 'academic_group_id' => $ids['Groups'][$row['group_code']]], false);
        }
        $groupCourses = array_column($records['Groups'], 'course_code', 'code');
        foreach ($records['Assignments'] as $row) {
            $group = $row['group_code'];
            $subject = $row['subject_code'];
            $faculty = $row['faculty_employee_id'];
            unset($row['group_code'], $row['subject_code'], $row['faculty_employee_id']);
            $assignments[$subject][$group][$faculty] = $this->insert('teaching_assignments', $row + [
                'academic_group_id' => $ids['Groups'][$group], 'subject_id' => $ids['Subjects'][$subject],
                'faculty_id' => $ids['Faculty'][$faculty], 'course_id' => $ids['Courses'][$groupCourses[$group]],
            ]);
        }
        foreach ($records['SessionLocks'] as $row) {
            $row['teaching_assignment_id'] = $assignments[$row['subject_code']][$row['group_code']][$row['faculty_employee_id']];
            $row['room_id'] = $ids['Rooms'][$row['room_code']] ?? null;
            unset($row['subject_code'], $row['group_code'], $row['faculty_employee_id'], $row['room_code']);
            $this->insert('session_locks', $row);
        }
        foreach ($records['GroupBlockedSlots'] as $row) {
            $row['academic_group_id'] = $ids['Groups'][$row['group_code']];
            unset($row['group_code']);
            $this->insert('group_blocked_slots', $row);
        }
        foreach ($records['RoomAllocations'] as $row) {
            $row['room_id'] = $ids['Rooms'][$row['room_code']];
            $row['school_id'] = $ids['Schools'][$row['school_code']];
            unset($row['room_code'], $row['school_code']);
            $this->insert('room_allocations', $row);
        }
        foreach ($records['Unavailability'] as $row) {
            $row['resource_id'] = $ids[$row['resource_type'] === 'FACULTY' ? 'Faculty' : 'Rooms'][$row['resource_code']];
            unset($row['resource_code']);
            $this->insert('unavailability', $row);
        }
    }

    private function insert(string $table, array $values, bool $timestamps = true): int
    {
        if ($timestamps) {
            $now = (new \DateTimeImmutable())->format(DATE_ATOM);
            $values += ['created_at' => $now, 'updated_at' => $now];
        }
        $params = array_map(static fn ($value) => match (true) {
            is_bool($value) => $value ? 'true' : 'false',
            is_array($value) => json_encode($value, JSON_THROW_ON_ERROR),
            default => $value,
        }, array_values($values));

        return (int) $this->db->fetchOne('INSERT INTO '.$table.' ('.implode(', ', array_keys($values)).') VALUES ('
            .implode(', ', array_fill(0, count($values), '?')).') RETURNING id', $params);
    }

    public function download(string $type): Response
    {
        $this->requireAdmin();
        if ($type === 'template') {
            return $this->format->download([], 'timetable_data_template.xlsx');
        }
        $records = $this->db->transactional(function (): array {
            $this->db->executeStatement('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY');
            $queries = [
                'Schools' => 'SELECT * FROM schools ORDER BY id',
                'Courses' => 'SELECT r.*, s.code AS school_code FROM courses r JOIN schools s ON s.id = r.school_id ORDER BY r.id',
                'Faculty' => "SELECT r.*, s.code AS school_code,
                    (SELECT string_agg(d.value, ', ') FROM jsonb_array_elements_text(r.allowed_days::jsonb) AS d(value)) AS allowed_days
                    FROM faculty r JOIN schools s ON s.id = r.school_id ORDER BY r.id",
                'Rooms' => 'SELECT r.*, s.code AS school_code FROM rooms r LEFT JOIN schools s ON s.id = r.school_id ORDER BY r.id',
                'Subjects' => 'SELECT r.*, s.code AS school_code FROM subjects r LEFT JOIN schools s ON s.id = r.school_id ORDER BY r.id',
                'Groups' => 'SELECT r.*, c.code AS course_code, p.code AS parent_group_code FROM academic_groups r JOIN courses c ON c.id = r.course_id LEFT JOIN academic_groups p ON p.id = r.parent_group_id ORDER BY r.id',
                'StudentMemberships' => 'SELECT s.*, g.code AS group_code FROM student_group_memberships m JOIN students s ON s.id = m.student_id JOIN academic_groups g ON g.id = m.academic_group_id ORDER BY g.id, s.enrollment_number',
                'Assignments' => 'SELECT a.*, s.code AS subject_code, g.code AS group_code, f.employee_id AS faculty_employee_id FROM teaching_assignments a JOIN subjects s ON s.id = a.subject_id JOIN academic_groups g ON g.id = a.academic_group_id JOIN faculty f ON f.id = a.faculty_id ORDER BY a.id',
                'SessionLocks' => 'SELECT l.*, s.code AS subject_code, g.code AS group_code, f.employee_id AS faculty_employee_id, r.code AS room_code FROM session_locks l JOIN teaching_assignments a ON a.id = l.teaching_assignment_id JOIN subjects s ON s.id = a.subject_id JOIN academic_groups g ON g.id = a.academic_group_id JOIN faculty f ON f.id = a.faculty_id LEFT JOIN rooms r ON r.id = l.room_id ORDER BY l.id',
                'GroupBlockedSlots' => 'SELECT b.*, g.code AS group_code FROM group_blocked_slots b JOIN academic_groups g ON g.id = b.academic_group_id ORDER BY b.id',
                'Unavailability' => "SELECT u.*, COALESCE(f.employee_id, r.code) AS resource_code FROM unavailability u
                    LEFT JOIN faculty f ON u.resource_type = 'FACULTY' AND f.id = u.resource_id
                    LEFT JOIN rooms r ON u.resource_type = 'ROOM' AND r.id = u.resource_id
                    WHERE f.id IS NOT NULL OR r.id IS NOT NULL ORDER BY u.id",
                'RoomAllocations' => 'SELECT a.*, r.code AS room_code, s.code AS school_code FROM room_allocations a JOIN rooms r ON r.id = a.room_id JOIN schools s ON s.id = a.school_id ORDER BY a.id',
            ];

            return array_map($this->db->fetchAllAssociative(...), $queries);
        });

        return $this->format->download($records, 'timetable_data_export.xlsx');
    }

    private function requireAdmin(): void
    {
        if (!$this->authorization->isGranted(PortalVoter::GLOBAL_ADMIN)) {
            throw new AccessDeniedHttpException();
        }
    }
}
