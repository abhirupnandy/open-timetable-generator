<?php

namespace App\Timetable;

use App\Security\Account;
use Doctrine\DBAL\Connection;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Security\Core\Authentication\Token\Storage\TokenStorageInterface;

final readonly class RunCatalog
{
    private const EXPORTS = [
        'timetable_master.xlsx', 'timetable_master.csv', 'timetable_by_day.xlsx',
        'timetable_by_faculty.xlsx', 'grid_by_group.xlsx', 'grid_by_faculty.xlsx', 'grid_by_room.xlsx',
    ];

    public function __construct(
        private Connection $db,
        private TokenStorageInterface $tokens,
        #[Autowire('%env(DATABASE_URL)%')] private string $databaseUrl,
    ) {
    }

    public function read(string $path, array $query): ?array
    {
        if ($this->databaseUrl === '') {
            return null;
        }
        if ($path === '/rooms/availability') {
            return $this->roomAvailability($query);
        }
        if (!preg_match('#^/timetable/runs(?:/([\w-]+))?$#D', $path, $matches)) {
            return null;
        }
        $account = $this->account();
        $global = $account->role === 'ADMIN' && $account->schoolId === null;
        $personal = in_array($account->role, ['FACULTY', 'STUDENT'], true);
        $conditions = [];
        $parameters = [];
        if ($personal || ($query['published'] ?? null) === 'true') {
            $conditions[] = "status = 'succeeded' AND published";
        }
        if (isset($matches[1])) {
            $conditions[] = 'id = ?';
            $parameters[] = $matches[1];
        } elseif (!$personal && !empty($query['status_filter'])) {
            $conditions[] = 'status = ?';
            $parameters[] = $query['status_filter'];
        }
        $where = $conditions ? ' WHERE '.implode(' AND ', $conditions) : '';
        if (!isset($matches[1])) {
            $rows = $this->db->fetchAllAssociative(
                'SELECT id, status, stage, started_at, finished_at, elapsed_seconds, max_time_seconds,
                        session_count, total_weighted_penalty, solver_status, error_summary,
                        cancel_requested, published, source_run_id, is_edited, files_json,
                        result_json IS NOT NULL AS has_result
                 FROM timetable_runs'.$where.' ORDER BY started_at DESC LIMIT 100',
                $parameters,
            );

            return array_map(fn (array $row) => $this->summary($row, $account, $global), $rows);
        }
        $row = $this->db->fetchAssociative(
            'SELECT *, result_json IS NOT NULL AS has_result FROM timetable_runs'.$where, $parameters,
        );
        if ($row === false) {
            throw new NotFoundHttpException('Run not found.');
        }
        $result = $row['has_result'] ? json_decode($row['result_json'], true, flags: JSON_THROW_ON_ERROR) : null;
        if (($query['scope'] ?? null) === 'school-faculty') {
            if (!$row['published'] || $row['status'] !== 'succeeded') {
                throw new NotFoundHttpException('Published timetable not found.');
            }
            return [
                'id' => $row['id'],
                'started_at' => $row['started_at'],
                'result' => $this->schoolFaculty($result ?? [], $account),
            ];
        }

        return $this->summary($row, $account, $global) + [
            'error_detail' => $global ? $row['error_detail'] : null,
            'log' => $global ? $row['log'] : '',
            'result' => $result === null ? null : $this->visibleResult($result, $account, $global),
        ];
    }

    public function csv(string $path): ?StreamedResponse
    {
        if (!preg_match('#^/timetable/runs/([\w-]+)/files/timetable_master\.csv$#D', $path, $matches)) {
            return null;
        }
        $run = $this->read('/timetable/runs/'.$matches[1], []);
        if ($run === null) {
            return null;
        }
        if ($run['result'] === null) {
            throw new NotFoundHttpException('File not found.');
        }
        $entries = $run['result']['entries'] ?? [];

        return new StreamedResponse(static function () use ($entries): void {
            $output = fopen('php://output', 'w');
            fputcsv($output, [
                'Session ID', 'Day', 'Start Period', 'End Period', 'Duration', 'Subject',
                'Course Code', 'Course Name', 'Academic Group Code', 'Academic Group Name',
                'Faculty', 'Room', 'School',
            ], escape: '', eol: "\r\n");
            foreach ($entries as $entry) {
                fputcsv($output, [
                    $entry['session_id'], $entry['day'], $entry['start_period'], $entry['end_period'],
                    $entry['end_period'] - $entry['start_period'] + 1, $entry['subject'],
                    $entry['course_code'], $entry['course_name'], $entry['group_code'], $entry['group_name'],
                    $entry['faculty'], ($entry['room'] ?? null) ?: 'ONLINE', $entry['school'] ?? '',
                ], escape: '', eol: "\r\n");
            }
            fclose($output);
        }, 200, [
            'Content-Type' => 'text/csv; charset=UTF-8',
            'Content-Disposition' => 'attachment; filename="timetable_master.csv"',
            'Cache-Control' => 'private, no-store',
            'X-Content-Type-Options' => 'nosniff',
        ]);
    }

    public function printable(string $id, string $by, array $query): ?array
    {
        if ($this->databaseUrl === '') {
            return null;
        }
        if (!in_array($by, ['group', 'faculty', 'room'], true)) {
            throw new UnprocessableEntityHttpException('Choose a group, faculty, or room timetable.');
        }
        $account = $this->account();
        $schoolView = ($query['scope'] ?? null) === 'school-faculty';
        $entity = $query['entity'] ?? null;
        $school = $query['school'] ?? null;
        if ($schoolView && ($account->role !== 'FACULTY' || !$account->canViewSchoolTimetables || $by !== 'faculty')) {
            throw new AccessDeniedHttpException('School faculty timetable access required.');
        }
        if (!$schoolView && $account->role === 'FACULTY' && ($by !== 'faculty' || $entity !== null)) {
            throw new AccessDeniedHttpException('You can only print your own timetable.');
        }
        if ($account->role === 'STUDENT' && ($by !== 'group' || $entity !== null)) {
            throw new AccessDeniedHttpException('You can only print your own timetable.');
        }
        if ($school !== null && ($account->role !== 'ADMIN' || $account->schoolId !== null)) {
            throw new AccessDeniedHttpException('Only the global administrator can filter by school.');
        }
        $run = $this->read('/timetable/runs/'.$id, $query) ?? throw new NotFoundHttpException('Run not found.');
        if ((!$schoolView && $run['status'] !== 'succeeded') || $run['result'] === null) {
            throw new ConflictHttpException('Only succeeded runs can be printed.');
        }
        if ($schoolView && $entity !== null && !in_array($entity, array_column($run['result']['entries'], 'faculty_code'), true)) {
            throw new AccessDeniedHttpException('Faculty timetable outside your school.');
        }
        if ($school !== null) {
            $run['result'] = $this->filter($run['result'], static fn (array $entry) => ($entry['school'] ?? '') === $school);
        }

        return $run;
    }

    private function roomAvailability(array $query): array
    {
        $account = $this->account();
        if ($account->role === 'STUDENT') {
            throw new AccessDeniedHttpException('Room availability is unavailable to students.');
        }
        $id = $query['run_id'] ?? null;
        if (!is_string($id) || $id === '') {
            throw new UnprocessableEntityHttpException('run_id is required.');
        }
        $personal = $account->role === 'FACULTY';
        $row = $this->db->fetchAssociative(
            "SELECT result_json FROM timetable_runs WHERE id = ? AND status = 'succeeded'"
            .($personal ? ' AND published' : ''),
            [$id],
        );
        if ($row === false || $row['result_json'] === null) {
            throw new NotFoundHttpException('Succeeded run not found.');
        }
        $global = $account->role === 'ADMIN' && $account->schoolId === null;
        $where = ['r.is_active'];
        $parameters = [];
        if (!$global) {
            $where[] = '(r.school_id = ? OR r.is_shared OR EXISTS (
                SELECT 1 FROM room_allocations a WHERE a.room_id = r.id AND a.school_id = ? AND a.is_active
            ))';
            $parameters = [$account->schoolId, $account->schoolId];
        }
        if (isset($query['room_id'])) {
            if (!is_numeric($query['room_id']) || (int) $query['room_id'] < 1) {
                throw new UnprocessableEntityHttpException('room_id must be a positive room ID.');
            }
            $where[] = 'r.id = ?';
            $parameters[] = (int) $query['room_id'];
        }
        $rooms = $this->db->fetchAllAssociative(
            'SELECT r.id, r.code, r.name, r.school_id, r.is_shared FROM rooms r WHERE '.implode(' AND ', $where),
            $parameters,
        );
        $codes = $names = [];
        foreach ($rooms as $index => &$room) {
            $codes[$room['code']] = $index;
            $names[$room['name']] = array_key_exists($room['name'], $names) ? null : $index;
            $room['occupied'] = [];
        }
        unset($room);
        $result = json_decode($row['result_json'], true, flags: JSON_THROW_ON_ERROR);
        $visible = array_fill_keys(array_column($this->visibleResult($result, $account, $global)['entries'], 'session_id'), true);
        foreach ($result['entries'] ?? [] as $entry) {
            $key = $entry['room'] ?? '';
            $index = $codes[$key] ?? $names[$key] ?? null;
            if ($index === null) {
                continue;
            }
            $open = isset($visible[$entry['session_id']]);
            $rooms[$index]['occupied'][] = [
                'day' => $entry['day'],
                'start_period' => $entry['start_period'],
                'end_period' => $entry['end_period'],
                'subject' => $open ? $entry['subject'] : null,
                'group' => $open ? ($entry['group_code'] ?: $entry['group_name']) : null,
                'faculty' => $open ? $entry['faculty'] : null,
            ];
        }

        return ['run_id' => $id, 'rooms' => $rooms];
    }

    private function account(): Account
    {
        $account = $this->tokens->getToken()?->getUser();
        if (!$account instanceof Account) {
            throw new AccessDeniedHttpException('Sign in to continue.');
        }

        return $account;
    }

    private function summary(array $row, Account $account, bool $global): array
    {
        $files = json_decode($row['files_json'] ?? '[]', true, flags: JSON_THROW_ON_ERROR);
        if ($row['has_result']) {
            $files = [...self::EXPORTS, ...array_diff($files, self::EXPORTS)];
        }
        $keys = array_fill_keys([
            'id', 'status', 'stage', 'started_at', 'finished_at', 'elapsed_seconds', 'max_time_seconds',
            'session_count', 'solver_status', 'cancel_requested', 'published', 'source_run_id', 'is_edited',
        ], true);
        $summary = array_intersect_key($row, $keys);
        if ($account->role === 'STUDENT') {
            $summary['session_count'] = null;
        }

        return $summary + [
            'total_weighted_penalty' => $global ? $row['total_weighted_penalty'] : null,
            'error' => $global ? $row['error_summary'] : ($row['error_summary'] ? 'Run failed' : null),
            'files' => $global ? $files : array_values(array_intersect($files, self::EXPORTS)),
        ];
    }

    private function visibleResult(array $result, Account $account, bool $global): array
    {
        if ($global) {
            if (array_filter($result['entries'] ?? [], fn ($entry) => empty($entry['school']))) {
                $byCourse = $this->db->fetchAllKeyValue(
                    'SELECT c.code, s.name FROM courses c JOIN schools s ON s.id = c.school_id',
                );
                $byFaculty = $this->db->fetchAllKeyValue(
                    'SELECT f.employee_id, s.name FROM faculty f JOIN schools s ON s.id = f.school_id',
                );
                foreach ($result['entries'] as &$entry) {
                    if (empty($entry['school'])) {
                        $entry['school'] = $byCourse[$entry['course_code'] ?? '']
                            ?? $byFaculty[$entry['faculty_code'] ?? ''] ?? '';
                    }
                }
                unset($entry);
            }
            return $result;
        }
        if ($account->role === 'STUDENT') {
            return $this->student($result, $account);
        }
        $school = $this->db->fetchAssociative('SELECT code, name FROM schools WHERE id = ?', [$account->schoolId]);
        $faculty = $account->role === 'FACULTY';
        $facultyCode = $faculty ? $this->db->fetchOne(
            'SELECT employee_id FROM faculty WHERE employee_id = ? AND is_active', [$account->facultyCode],
        ) : null;
        if ($faculty) {
            $result['scope'] = 'faculty';
        }
        return $this->filter($result, fn (array $entry) => $school !== false
            && $this->belongsToSchool($entry, $school)
            && (!$faculty || ($facultyCode !== false && ($entry['faculty_code'] ?? null) === $facultyCode)));
    }

    private function schoolFaculty(array $result, Account $account): array
    {
        if ($account->role !== 'FACULTY' || !$account->canViewSchoolTimetables) {
            throw new AccessDeniedHttpException('School faculty timetable access required.');
        }
        $school = $this->db->fetchAssociative('SELECT code, name FROM schools WHERE id = ?', [$account->schoolId]);
        if ($school === false) {
            throw new AccessDeniedHttpException('School faculty timetable access required.');
        }
        $codes = array_fill_keys($this->db->fetchFirstColumn(
            'SELECT employee_id FROM faculty WHERE school_id = ? AND is_active', [$account->schoolId],
        ), true);
        $calendar = $result['calendar'] ?? [];
        unset($calendar['group_blocked_slots']);

        return [
            'scope' => 'school-faculty',
            'entries' => array_values(array_filter($result['entries'] ?? [], fn (array $entry) =>
                isset($codes[$entry['faculty_code'] ?? '']) && $this->belongsToSchool($entry, $school))),
            'calendar' => $calendar,
        ];
    }

    private function student(array $result, Account $account): array
    {
        $memberships = $this->db->fetchAllAssociative(<<<'SQL'
            SELECT g.code AS group_code, s.code, s.name
            FROM student_group_memberships m JOIN students st ON st.id = m.student_id
            JOIN academic_groups g ON g.id = m.academic_group_id
            JOIN courses c ON c.id = g.course_id JOIN schools s ON s.id = c.school_id
            WHERE st.enrollment_number = ? AND g.is_active
            SQL, [$account->studentEnrollment]);
        $schoolsByGroup = [];
        foreach ($memberships as $membership) {
            $group = $membership['group_code'];
            $seen = [];
            while ($group !== null && !isset($seen[$group])) {
                $seen[$group] = true;
                $schoolsByGroup[$group][] = $membership;
                $group = $result['group_parents'][$group] ?? null;
            }
        }
        $scoped = $this->filter($result, function (array $entry) use ($schoolsByGroup): bool {
            foreach (($entry['attending_group_codes'] ?? []) ?: [$entry['group_code']] as $group) {
                foreach ($schoolsByGroup[$group] ?? [] as $school) {
                    if ($this->belongsToSchool($entry, $school)) {
                        return true;
                    }
                }
            }
            return false;
        });

        return ['scope' => 'student'] + array_intersect_key(
            $scoped, array_fill_keys(['entries', 'calendar', 'group_parents'], true),
        );
    }

    private function belongsToSchool(array $entry, array $school): bool
    {
        return !empty($entry['school_code'])
            ? $entry['school_code'] === $school['code']
            : ($entry['school'] ?? null) === $school['name'];
    }

    private function filter(array $result, callable $visible): array
    {
        $entries = array_values(array_filter($result['entries'] ?? [], $visible));
        $groups = [];
        $parents = [];
        foreach ($entries as $entry) {
            foreach ([$entry['group_code'], ...($entry['attending_group_codes'] ?? [])] as $code) {
                while ($code !== null && !isset($groups[$code])) {
                    $groups[$code] = true;
                    if (!array_key_exists($code, $result['group_parents'] ?? [])) {
                        break;
                    }
                    $parents[$code] = $result['group_parents'][$code];
                    $code = $parents[$code];
                }
            }
        }
        $result['entries'] = $entries;
        $result['group_parents'] = $parents;
        $result['calendar']['group_blocked_slots'] = array_values(array_filter(
            $result['calendar']['group_blocked_slots'] ?? [], fn ($block) => isset($groups[$block['group_code']]),
        ));
        unset($result['score_report'], $result['diagnostics']);
        if (!empty($result['validation'])) {
            $result['validation'] = [
                'is_valid' => $result['validation']['is_valid'],
                'conflicts' => 0,
                'violations' => [],
            ];
        }

        return $result;
    }
}
