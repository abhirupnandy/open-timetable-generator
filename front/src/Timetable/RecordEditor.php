<?php

namespace App\Timetable;

use App\Security\PortalVoter;
use Doctrine\DBAL\ArrayParameterType;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\Exception\ConstraintViolationException;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Security\Core\Authorization\AuthorizationCheckerInterface;

final readonly class RecordEditor
{
    private const TABLES = [
        'schools' => 'schools', 'courses' => 'courses', 'groups' => 'academic_groups',
        'subjects' => 'subjects', 'faculty' => 'faculty', 'rooms' => 'rooms',
        'assignments' => 'teaching_assignments',
    ];

    private const FIELDS = [
        'schools' => ['code', 'name'],
        'courses' => ['code', 'name', 'school_id', 'duration_years', 'total_semesters'],
        'groups' => ['code', 'name', 'group_type', 'course_id', 'parent_group_id', 'capacity'],
        'subjects' => ['code', 'name', 'school_id', 'subject_type'],
        'faculty' => ['employee_id', 'name', 'email', 'school_id', 'designation', 'time_preference', 'preferred_day_off', 'allowed_days'],
        'rooms' => ['code', 'name', 'room_type', 'school_id', 'capacity', 'is_shared'],
        'assignments' => ['subject_id', 'course_id', 'academic_group_id', 'faculty_id', 'sessions_per_week',
            'duration_periods', 'mode', 'required_room_type', 'allow_across_lunch',
            'allow_during_staggered_lunch'],
    ];

    public function __construct(
        private Connection $db,
        private SchoolRecords $records,
        private RecordCleanup $cleanup,
        private AuthorizationCheckerInterface $authorization,
    ) {
    }

    public function save(string $resource, ?int $id, array $values): void
    {
        $table = self::TABLES[$resource];
        try {
            $this->db->transactional(function () use ($resource, $table, $id, $values): void {
                $this->lock();
                $row = $id === null ? null : $this->records->read("/$resource/$id", []);
                $this->requireAccess(PortalVoter::RECORD_WRITE, ['resource' => $resource, 'row' => $row]);
                $values = array_intersect_key($values, array_flip([...self::FIELDS[$resource], 'is_active']));
                foreach (['school_id' => 'schools', 'course_id' => 'courses', 'faculty_id' => 'faculty',
                    'academic_group_id' => 'groups', 'subject_id' => 'subjects', 'parent_group_id' => 'groups'] as $key => $ref) {
                    if (isset($values[$key])) {
                        $this->records->read('/'.$ref.'/'.$values[$key], []);
                    }
                }
                $this->relationships($resource, $id, $values, $row);
                foreach ($values as &$value) {
                    $value = match (true) {
                        is_bool($value) => $value ? 'true' : 'false',
                        is_array($value) => json_encode($value, JSON_THROW_ON_ERROR),
                        default => $value,
                    };
                }
                unset($value);
                $values['updated_at'] = (new \DateTimeImmutable())->format(DATE_ATOM);
                if ($id === null) {
                    $this->db->insert($table, $values + ['created_at' => $values['updated_at']]);
                } else {
                    $this->db->update($table, $values, ['id' => $id]);
                }
            });
        } catch (ConstraintViolationException $error) {
            throw new ConflictHttpException('A record already uses these values or a related record is invalid.', $error);
        }
    }

    public function delete(string $resource, array $ids): void
    {
        if (!$ids || array_filter($ids, static fn ($id) => !is_int($id) || $id < 1)) {
            throw new UnprocessableEntityHttpException('Select valid records and confirm deletion.');
        }
        $ids = array_values(array_unique($ids));
        if ($resource === 'schools') {
            $this->cleanup->clear(['mode' => 'schools', 'ids' => $ids, 'confirm' => true]);

            return;
        }
        $table = self::TABLES[$resource];
        try {
            $this->db->transactional(function () use ($resource, $table, $ids): void {
                $this->lock();
                foreach ($ids as $id) {
                    $row = $this->records->read("/$resource/$id", []);
                    if ($resource === 'rooms') {
                        $this->requireAccess(PortalVoter::ROOM_DELETE, $row);
                    } else {
                        $this->requireAccess(PortalVoter::RECORD_WRITE, ['resource' => $resource, 'row' => $row]);
                    }
                }
                if ($resource === 'rooms') {
                    foreach (['room_allocations' => 'school allocations', 'session_locks' => 'session locks'] as $relation => $label) {
                        if ($this->db->fetchOne("SELECT 1 FROM $relation WHERE room_id IN (?) LIMIT 1", [$ids], [ArrayParameterType::INTEGER])) {
                            throw new ConflictHttpException("Remove $label for the selected rooms first.");
                        }
                    }
                }
                if (in_array($resource, ['faculty', 'rooms'], true)) {
                    $this->db->executeStatement('DELETE FROM unavailability WHERE resource_type = ? AND resource_id IN (?)',
                        [$resource === 'faculty' ? 'FACULTY' : 'ROOM', $ids], [\Doctrine\DBAL\ParameterType::STRING, ArrayParameterType::INTEGER]);
                }
                $this->db->executeStatement("DELETE FROM $table WHERE id IN (?)", [$ids], [ArrayParameterType::INTEGER]);
            });
        } catch (ConstraintViolationException $error) {
            throw new ConflictHttpException('A selected record is still in use.', $error);
        }
    }

    private function relationships(string $resource, ?int $id, array $values, ?array $row): void
    {
        if ($resource === 'assignments') {
            if (!$this->db->fetchOne('SELECT 1 FROM academic_groups WHERE id = ? AND course_id = ?',
                [$values['academic_group_id'], $values['course_id']])) {
                throw new UnprocessableEntityHttpException('Choose a group in the same course.');
            }
            if (!$this->db->fetchOne('SELECT 1 FROM subjects s JOIN courses c ON c.id = ?
                WHERE s.id = ? AND (s.school_id IS NULL OR s.school_id = c.school_id)', [$values['course_id'], $values['subject_id']])) {
                throw new UnprocessableEntityHttpException('Choose a shared subject or a subject in the course’s school.');
            }
        }
        if ($resource === 'groups') {
            if ($row !== null && $row['course_id'] !== $values['course_id']
                && $this->db->fetchOne('SELECT EXISTS(SELECT 1 FROM academic_groups WHERE parent_group_id = ?)
                    OR EXISTS(SELECT 1 FROM teaching_assignments WHERE academic_group_id = ?)', [$id, $id])) {
                throw new UnprocessableEntityHttpException('A group with batches or assignments cannot change courses.');
            }
            $parent = $values['parent_group_id'];
            $seen = $id === null ? [] : [$id => true];
            while ($parent !== null) {
                if (isset($seen[$parent])) {
                    throw new UnprocessableEntityHttpException('Group hierarchy contains a cycle.');
                }
                $seen[$parent] = true;
                $parentRow = $this->db->fetchAssociative('SELECT parent_group_id FROM academic_groups WHERE id = ? AND course_id = ?',
                    [$parent, $values['course_id']]);
                if ($parentRow === false) {
                    throw new UnprocessableEntityHttpException('Choose a parent group in the same course.');
                }
                $parent = $parentRow['parent_group_id'];
            }
        }
        if ($resource === 'courses' && $row !== null && $row['school_id'] !== $values['school_id']
            && $this->db->fetchOne('SELECT 1 FROM teaching_assignments a JOIN subjects s ON s.id = a.subject_id
                WHERE a.course_id = ? AND s.school_id <> ?', [$id, $values['school_id']])) {
            throw new UnprocessableEntityHttpException('The selected school must match the course’s assigned subjects.');
        }
        if ($resource === 'subjects' && $row !== null && $values['school_id'] !== null && $row['school_id'] !== $values['school_id']
            && $this->db->fetchOne('SELECT 1 FROM teaching_assignments a JOIN courses c ON c.id = a.course_id
                WHERE a.subject_id = ? AND c.school_id <> ?', [$id, $values['school_id']])) {
            throw new UnprocessableEntityHttpException('The selected school must match the subject’s assignments.');
        }
    }

    private function lock(): void
    {
        $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [RecordCleanup::SCHEDULING_LOCK]);
    }

    private function requireAccess(string $permission, array $subject): void
    {
        if (!$this->authorization->isGranted($permission, $subject)) {
            throw new AccessDeniedHttpException();
        }
    }
}
