<?php

namespace App\Timetable;

use App\Security\Account;
use Doctrine\DBAL\Connection;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Security\Core\Authentication\Token\Storage\TokenStorageInterface;

final readonly class SchoolRecords
{
    private const SOURCES = [
        'schools' => ['SELECT r.* FROM schools r', 'r.id', 'r.code'],
        'courses' => [
            'SELECT r.*, s.name AS school_name FROM courses r JOIN schools s ON s.id = r.school_id',
            'r.school_id', 'r.code',
        ],
        'groups' => [
            'SELECT r.*, c.name AS course_name, parent.name AS parent_group_name
             FROM academic_groups r JOIN courses c ON c.id = r.course_id
             LEFT JOIN academic_groups parent ON parent.id = r.parent_group_id',
            'c.school_id', 'r.code',
        ],
        'subjects' => [
            'SELECT r.*, s.name AS school_name FROM subjects r LEFT JOIN schools s ON s.id = r.school_id',
            'r.school_id', 'r.code',
        ],
        'faculty' => ['SELECT r.* FROM faculty r', 'r.school_id', 'r.employee_id'],
        'rooms' => [
            'SELECT r.*, s.name AS school_name FROM rooms r LEFT JOIN schools s ON s.id = r.school_id',
            'r.school_id', 'r.code',
        ],
        'assignments' => [
            'SELECT r.*, c.name AS course_name, subject.name AS subject_name,
                    g.name AS academic_group_name, f.name AS faculty_name
             FROM teaching_assignments r JOIN courses c ON c.id = r.course_id
             JOIN subjects subject ON subject.id = r.subject_id
             JOIN academic_groups g ON g.id = r.academic_group_id
             JOIN faculty f ON f.id = r.faculty_id',
            'c.school_id', 'r.id',
        ],
    ];

    public function __construct(
        private Connection $db,
        private TokenStorageInterface $tokens,
        #[Autowire('%env(DATABASE_URL)%')] private string $databaseUrl,
    ) {
    }

    public function read(string $path, array $query): ?array
    {
        if ($this->databaseUrl === ''
            || !preg_match('#^/([a-z]+)(?:/(\d+))?$#D', $path, $matches)
            || !isset(self::SOURCES[$matches[1]])
        ) {
            return null;
        }
        $user = $this->tokens->getToken()?->getUser();
        if (!$user instanceof Account || !in_array($user->role, ['ADMIN', 'COORDINATOR'], true)) {
            throw new AccessDeniedHttpException('Only administrators and coordinators can view these records.');
        }
        $resource = $matches[1];
        [$sql, $schoolField, $order] = self::SOURCES[$resource];
        $global = $user->role === 'ADMIN' && $user->schoolId === null;
        $conditions = $parameters = [];
        if (!$global) {
            $conditions[] = match ($resource) {
                'rooms' => '(r.school_id = ? OR r.is_shared OR EXISTS (
                    SELECT 1 FROM room_allocations a WHERE a.room_id = r.id AND a.school_id = ? AND a.is_active
                ))',
                'subjects' => '(r.school_id = ? OR r.school_id IS NULL)',
                default => "$schoolField = ?",
            };
            $parameters[] = $user->schoolId;
            if ($resource === 'rooms') {
                $parameters[] = $user->schoolId;
            }
        }
        if (isset($matches[2])) {
            $conditions[] = 'r.id = ?';
            $parameters[] = (int) $matches[2];
        } elseif ($resource !== 'schools' && isset($query['school_id']) && $query['school_id'] !== '') {
            $requested = filter_var($query['school_id'], FILTER_VALIDATE_INT);
            if ($requested === false) {
                throw new UnprocessableEntityHttpException('school_id must be an integer.');
            }
            if (!$global && $resource !== 'faculty' && $requested !== $user->schoolId) {
                throw new AccessDeniedHttpException('School is outside your school scope.');
            }
            $conditions[] = $resource === 'subjects'
                ? '(r.school_id = ? OR r.school_id IS NULL)' : "$schoolField = ?";
            $parameters[] = $requested;
        }
        if ($conditions) {
            $sql .= ' WHERE '.implode(' AND ', $conditions);
        }
        $rows = $this->db->fetchAllAssociative($sql.' ORDER BY '.$order, $parameters);
        if ($resource === 'faculty') {
            foreach ($rows as &$row) {
                if (is_string($row['allowed_days'])) {
                    $row['allowed_days'] = json_decode($row['allowed_days'], true, flags: JSON_THROW_ON_ERROR);
                }
            }
            unset($row);
        }
        if (isset($matches[2])) {
            return $rows[0] ?? throw new NotFoundHttpException('Record not found.');
        }

        return $rows;
    }
}
