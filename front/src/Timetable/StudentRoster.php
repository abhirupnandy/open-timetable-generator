<?php

namespace App\Timetable;

use App\Security\PortalVoter;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\Exception\ConstraintViolationException;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Security\Core\Authorization\AuthorizationCheckerInterface;

final readonly class StudentRoster
{
    public function __construct(
        private WorkbookFormat $format,
        private Connection $db,
        private AuthorizationCheckerInterface $authorization,
    ) {
    }

    public function template(): Response
    {
        $this->requireAdmin();

        return $this->format->download([], 'student_roster_template.xlsx', 'workbook_roster');
    }

    public function import(string $path, string $domain, ?int $id, array $group, bool $replace): array
    {
        $this->requireAdmin();
        $domain = strtolower(trim($domain));
        if (!filter_var('student@'.$domain, FILTER_VALIDATE_EMAIL)) {
            throw new UnprocessableEntityHttpException('Enter an email domain such as university.edu.');
        }
        [$records, $issues] = $this->format->parse($path, 'workbook_roster');
        if ($issues) {
            return ['ok' => false, 'issues' => $issues];
        }
        $students = [];
        foreach ($records['Students'] as $row => $student) {
            $number = $student['enrollment_number'];
            $email = $number.'@'.$domain;
            if (isset($students[$number]) || !filter_var($email, FILTER_VALIDATE_EMAIL) || strlen($email) > 254) {
                $issues[] = WorkbookFormat::issue('Students', $row, 'enrollment_number',
                    isset($students[$number]) ? 'Duplicate enrollment number.' : 'This enrollment number cannot be used before @ in an email address.');
            } else {
                $students[$number] = [$number, $student['name'], $email];
            }
        }
        if (!$students && !$issues) {
            $issues[] = WorkbookFormat::issue('Students', null, null, 'Add at least one student.');
        }
        if ($issues) {
            return ['ok' => false, 'issues' => $issues];
        }
        ksort($students);
        try {
            $this->db->transactional(function () use ($id, $group, $replace, $students): void {
                $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [RecordCleanup::SCHEDULING_LOCK]);
                if ($this->db->fetchOne("SELECT 1 FROM timetable_runs WHERE status = 'running' LIMIT 1")) {
                    throw new UnprocessableEntityHttpException('Finish or cancel the active timetable run before changing roster data.');
                }
                if ($id === null) {
                    $id = $this->createGroup($group);
                } elseif (!$this->db->fetchOne('SELECT id FROM academic_groups WHERE id = ? AND is_active FOR UPDATE', [$id])) {
                    throw new UnprocessableEntityHttpException('Choose an active group or batch.');
                }
                if ($replace) {
                    $this->db->executeStatement('DELETE FROM student_group_memberships WHERE academic_group_id = ?', [$id]);
                }
                foreach ($students as $student) {
                    $studentId = $this->db->fetchOne('INSERT INTO students (enrollment_number, name, email)
                        VALUES (?, ?, ?) ON CONFLICT (enrollment_number) DO UPDATE
                        SET name = EXCLUDED.name, email = EXCLUDED.email RETURNING id', $student);
                    $this->db->executeStatement('INSERT INTO student_group_memberships (student_id, academic_group_id)
                        VALUES (?, ?) ON CONFLICT DO NOTHING', [$studentId, $id]);
                }
            });
        } catch (ConstraintViolationException $error) {
            throw new UnprocessableEntityHttpException('Could not save the roster. Check whether the group code exists.', $error);
        }

        return ['ok' => true, 'counts' => ['Students' => count($students), 'Groups created' => $id === null ? 1 : 0], 'issues' => []];
    }

    private function createGroup(array $group): int
    {
        $type = $group['group_type'];
        $parent = $group['parent_group_id'];
        if (!in_array($type, ['GROUP', 'BATCH'], true) || !$group['code'] || mb_strlen($group['code']) > 50
            || !$group['name'] || mb_strlen($group['name']) > 150 || ($type === 'BATCH' && !$parent)
            || ($group['capacity'] !== null && ($group['capacity'] < 1 || $group['capacity'] > 2147483647))) {
            throw new UnprocessableEntityHttpException('Enter a valid code, name, and group type. Batches require a parent group.');
        }
        $course = $group['course_id'];
        if (!$this->db->fetchOne('SELECT id FROM courses WHERE id = ? AND is_active', [$course])) {
            throw new UnprocessableEntityHttpException('Choose an active course.');
        }
        if ($parent !== null && !$this->db->fetchOne('SELECT id FROM academic_groups WHERE id = ? AND course_id = ? AND is_active', [$parent, $course])) {
            throw new UnprocessableEntityHttpException('Choose an active parent in the same course.');
        }

        return (int) $this->db->fetchOne('INSERT INTO academic_groups
            (code, name, group_type, course_id, parent_group_id, capacity, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, true, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) RETURNING id',
            [$group['code'], $group['name'], $type, $course, $parent, $group['capacity']]);
    }

    private function requireAdmin(): void
    {
        if (!$this->authorization->isGranted(PortalVoter::GLOBAL_ADMIN)) {
            throw new AccessDeniedHttpException();
        }
    }
}
