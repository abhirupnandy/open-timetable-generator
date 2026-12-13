<?php

namespace App\Timetable;

use Doctrine\DBAL\Connection;
use Symfony\Component\DependencyInjection\Attribute\Autowire;

final readonly class SchedulingOverview
{
    public function __construct(
        private Connection $db,
        #[Autowire('%env(DATABASE_URL)%')] private string $databaseUrl,
    ) {
    }

    public function globalCounts(): ?array
    {
        if ($this->databaseUrl === '') {
            return null;
        }

        return $this->db->fetchAssociative(<<<'SQL'
            SELECT
                (SELECT COUNT(*) FROM schools) AS schools,
                (SELECT COUNT(*) FROM courses) AS courses,
                (SELECT COUNT(*) FROM faculty) AS faculty,
                (SELECT COUNT(*) FROM rooms) AS rooms,
                (SELECT COUNT(*) FROM subjects) AS subjects,
                (SELECT COUNT(*) FROM academic_groups) AS academic_groups,
                (SELECT COUNT(DISTINCT student_id) FROM student_group_memberships) AS students,
                (SELECT COUNT(*) FROM teaching_assignments) AS teaching_assignments,
                (SELECT COUNT(*) FROM unavailability WHERE
                    (resource_type = 'FACULTY' AND resource_id IN (SELECT id FROM faculty))
                    OR (resource_type = 'ROOM' AND resource_id IN (SELECT id FROM rooms))
                ) AS unavailability,
                (SELECT COUNT(*) FROM group_blocked_slots) AS group_blocked_slots,
                (SELECT COUNT(*) FROM session_locks) AS session_locks,
                ((SELECT COUNT(*) FROM schools WHERE is_active) = 1 AND EXISTS (
                    SELECT 1 FROM academic_groups g
                    JOIN courses c ON c.id = g.course_id
                    JOIN schools s ON s.id = c.school_id
                    WHERE g.code = 'BTECH-Y1-ENV-JOINT' AND g.is_active
                      AND s.code = 'SOAI' AND s.is_active
                )) AS soai_sample_available
            SQL);
    }
}
