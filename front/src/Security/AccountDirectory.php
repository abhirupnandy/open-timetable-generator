<?php

namespace App\Security;

use Doctrine\DBAL\Connection;
use Doctrine\DBAL\Exception\UniqueConstraintViolationException;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Security\Core\Authorization\AuthorizationCheckerInterface;
use Symfony\Component\Security\Core\Authentication\Token\Storage\TokenStorageInterface;

final readonly class AccountDirectory
{
    public function __construct(
        private Connection $db,
        private TokenStorageInterface $tokens,
        private AuthorizationCheckerInterface $authorization,
        private KeycloakRealms $realms,
    ) {
    }

    public function list(array $query): array
    {
        $type = AccountType::tryFrom($query['type'] ?? '') ?? throw new UnprocessableEntityHttpException('Choose an account type.');
        if (!$this->authorization->isGranted(PortalVoter::ACCOUNT_DIRECTORY, $type)) {
            throw new AccessDeniedHttpException();
        }
        $user = $this->tokens->getToken()->getUser();
        $scope = $user->schoolId;
        $conditions = ['u.role = ?'];
        $params = [$type->role()];
        if ($type->role() === 'ADMIN') {
            $conditions[] = $type === AccountType::GlobalAdmin ? 'u.school_id IS NULL' : 'u.school_id IS NOT NULL';
        }
        if (!empty($query['school_id'])) {
            $school = filter_var($query['school_id'], FILTER_VALIDATE_INT, ['options' => ['min_range' => 1, 'max_range' => 2147483647]]);
            if ($school === false || !in_array($type, [AccountType::Coordinator, AccountType::Faculty, AccountType::Student], true)) {
                throw new UnprocessableEntityHttpException('Choose a valid school.');
            }
            if ($scope !== null && $scope !== $school) {
                throw new AccessDeniedHttpException();
            }
            $scope = $school;
        }
        if ($scope !== null) {
            $conditions[] = match ($type) {
                AccountType::Faculty => 'f.school_id = ? AND (u.school_id IS NULL OR u.school_id = f.school_id)',
                AccountType::Student => 'EXISTS (SELECT 1 FROM students st JOIN student_group_memberships m ON m.student_id = st.id
                    JOIN academic_groups g ON g.id = m.academic_group_id JOIN courses c ON c.id = g.course_id
                    WHERE st.enrollment_number = u.student_enrollment_number AND g.is_active AND c.school_id = ?)',
                default => 'u.school_id = ?',
            };
            $params[] = $scope;
        }
        $status = $query['status'] ?? '';
        if ($status !== '') {
            $conditions[] = match ($status) {
                'active' => 'u.is_active',
                'inactive' => 'NOT u.is_active',
                default => throw new UnprocessableEntityHttpException('Choose a valid account status.'),
            };
        }

        return $this->db->fetchAllAssociative(
            'SELECT u.id, u.username, u.full_name, u.role, u.student_enrollment_number, u.is_active, s.name AS school_name
             FROM users u LEFT JOIN faculty f ON u.faculty_employee_id = f.employee_id
             LEFT JOIN schools s ON s.id = COALESCE(u.school_id, f.school_id)
             WHERE '.implode(' AND ', $conditions).' ORDER BY u.username', $params,
        );
    }

    public function all(): array
    {
        $this->requireAdmin();

        return $this->db->fetchAllAssociative('SELECT id, username, full_name, role, school_id, faculty_employee_id,
            student_enrollment_number, is_active, keycloak_subject FROM users ORDER BY username');
    }

    public function save(?int $id, array $values): void
    {
        $current = $this->requireAdmin();
        $this->db->transactional(function () use ($id, $values, $current): void {
            $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [\App\Timetable\RecordCleanup::SCHEDULING_LOCK]);
            $existing = $id === null ? null : $this->db->fetchAssociative('SELECT * FROM users WHERE id = ? FOR UPDATE', [$id]);
            if ($existing === false) {
                throw new NotFoundHttpException('Account not found.');
            }
            if ($id === $current->id && (!$values['is_active'] || $values['role'] !== 'ADMIN'
                || $values['school_id'] !== null || $existing['keycloak_subject'] !== $values['keycloak_subject'])) {
                throw new ConflictHttpException('You cannot remove your own global access.');
            }
            if ($values['keycloak_subject'] === '' || mb_strlen($values['keycloak_subject']) > 255) {
                throw new UnprocessableEntityHttpException('Enter the user ID from the configured Keycloak realm.');
            }
            if ($values['school_id'] !== null && !$this->db->fetchOne('SELECT id FROM schools WHERE id = ?', [$values['school_id']])) {
                throw new UnprocessableEntityHttpException('Select an existing school.');
            }
            if ($values['role'] === 'FACULTY' && !$this->db->fetchOne('SELECT id FROM faculty WHERE employee_id = ?', [$values['faculty_employee_id']])) {
                throw new UnprocessableEntityHttpException('Select an existing faculty member.');
            }
            if ($values['role'] === 'STUDENT' && ($values['student_enrollment_number'] === '' || mb_strlen($values['student_enrollment_number']) > 50)) {
                throw new UnprocessableEntityHttpException('Enter a valid enrollment number.');
            }
            if ($this->db->fetchOne('SELECT id FROM users WHERE LOWER(username) = LOWER(?) AND id <> ?', [$values['username'], $id ?? 0])) {
                throw new ConflictHttpException('Username is already taken.');
            }
            $values['keycloak_issuer'] = $this->realms->accountIssuer(AccountType::fromRecord($values));
            $values['is_active'] = $values['is_active'] ? 'true' : 'false';
            $values['updated_at'] = (new \DateTimeImmutable())->format(DATE_ATOM);
            try {
                if ($id === null) {
                    $this->db->insert('users', $values + ['created_at' => $values['updated_at'], 'password_hash' => '!']);
                } else {
                    $this->db->update('users', $values, ['id' => $id]);
                }
            } catch (UniqueConstraintViolationException $error) {
                throw new ConflictHttpException('This username or Keycloak identity is already linked.', $error);
            }
        });
    }

    private function requireAdmin(): Account
    {
        if (!$this->authorization->isGranted(PortalVoter::GLOBAL_ADMIN)) {
            throw new AccessDeniedHttpException();
        }

        return $this->tokens->getToken()->getUser();
    }
}
