<?php

namespace App\Timetable;

use App\Security\Account;
use Doctrine\DBAL\ArrayParameterType;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\Exception\ForeignKeyConstraintViolationException;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Security\Core\Authentication\Token\Storage\TokenStorageInterface;

final readonly class RecordCleanup
{
    // Serializes scheduling mutations and run creation.
    public const SCHEDULING_LOCK = 0x4F544744;

    private const TABLES = [
        'schools' => 'schools', 'courses' => 'courses', 'faculty' => 'faculty',
        'subjects' => 'subjects', 'groups' => 'academic_groups', 'students' => 'students',
        'student_memberships' => 'student_group_memberships', 'teaching_assignments' => 'teaching_assignments',
        'room_allocations' => 'room_allocations', 'unavailability' => 'unavailability',
        'session_locks' => 'session_locks', 'group_blocked_slots' => 'group_blocked_slots',
    ];

    public function __construct(
        private Connection $db,
        private TokenStorageInterface $tokens,
        #[Autowire('%env(DATABASE_URL)%')] private string $databaseUrl,
    ) {
    }

    public function clear(array $options): ?array
    {
        if ($this->databaseUrl === '') {
            return null;
        }
        $account = $this->tokens->getToken()?->getUser();
        if (!$account instanceof Account || $account->role !== 'ADMIN' || $account->schoolId !== null) {
            throw new AccessDeniedHttpException('Only the global administrator can clear scheduling data.');
        }
        $mode = $options['mode'] ?? null;
        $ids = $options['ids'] ?? [];
        if (!in_array($mode, ['all', 'schools', 'batches'], true) || ($options['confirm'] ?? null) !== true
            || !is_array($ids) || array_filter($ids, fn ($id) => !is_int($id) || $id < 1 || $id > 2147483647)
        ) {
            throw new UnprocessableEntityHttpException('Select records and confirm deletion.');
        }
        if (($mode === 'all') === ($ids !== [])) {
            throw new ConflictHttpException($mode === 'all'
                ? 'Clear all works without a selection.' : 'Select at least one record to clear.');
        }
        $ids = array_values(array_unique($ids));
        try {
            return $this->db->transactional(function () use ($mode, $ids): array {
                $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [self::SCHEDULING_LOCK]);
                if ($this->db->fetchOne("SELECT 1 FROM timetable_runs WHERE status = 'running' LIMIT 1")) {
                    throw new ConflictHttpException('Finish or cancel the active timetable run before clearing data.');
                }
                $table = $mode === 'batches' ? 'academic_groups' : 'schools';
                $where = match ($mode) {
                    'batches' => " WHERE id IN (?) AND group_type = 'BATCH'",
                    'schools' => ' WHERE id IN (?)',
                    default => '',
                };
                $parameters = $where === '' ? [] : [$ids];
                $types = $where === '' ? [] : [ArrayParameterType::INTEGER];
                $locked = $this->db->fetchFirstColumn("SELECT id FROM $table$where ORDER BY id FOR UPDATE", $parameters, $types);
                if ($mode !== 'all' && count($locked) !== count($ids)) {
                    throw new ConflictHttpException('A selected record is no longer available. Review the selection.');
                }
                $before = $this->counts();
                $this->db->executeStatement("DELETE FROM $table$where", $parameters, $types);
                if ($mode === 'all') {
                    $this->db->executeStatement('DELETE FROM subjects');
                    $this->db->executeStatement('DELETE FROM students');
                    $this->db->executeStatement('DELETE FROM unavailability');
                    $this->db->executeStatement('UPDATE timetable_runs SET published = false WHERE published');
                }
                $after = $this->counts();
                $removed = [];
                foreach ($before as $name => $count) {
                    $removed[$name] = $count - $after[$name];
                }
                return [
                    'removed' => $removed,
                    'rooms_retained' => (int) $this->db->fetchOne('SELECT COUNT(*) FROM rooms'),
                ];
            });
        } catch (ForeignKeyConstraintViolationException $error) {
            throw new ConflictHttpException('A selected record is still in use.', $error);
        }
    }

    private function counts(): array
    {
        $columns = [];
        foreach (self::TABLES as $key => $table) {
            $columns[] = "(SELECT COUNT(*) FROM $table) AS $key";
        }
        $columns[] = '(SELECT COUNT(*) FROM users WHERE school_id IS NOT NULL) AS school_accounts';

        return $this->db->fetchAssociative('SELECT '.implode(', ', $columns));
    }
}
