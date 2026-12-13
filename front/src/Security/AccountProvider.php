<?php

namespace App\Security;

use Doctrine\DBAL\Connection;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\Security\Core\Exception\UnsupportedUserException;
use Symfony\Component\Security\Core\Exception\UserNotFoundException;
use Symfony\Component\Security\Core\Exception\AuthenticationException;
use Symfony\Component\Security\Core\User\UserInterface;
use Symfony\Component\Security\Core\User\UserProviderInterface;

final readonly class AccountProvider implements UserProviderInterface
{
    public function __construct(
        private Connection $db,
        private RequestStack $requests,
        private KeycloakRealms $realms,
        #[Autowire('%env(DATABASE_URL)%')] private string $databaseUrl,
    ) {
    }

    public function passwordClient(string $username): KeycloakClient
    {
        $issuer = $this->databaseUrl === '' ? false : $this->db->fetchOne(
            'SELECT keycloak_issuer FROM users WHERE LOWER(username) = LOWER(?) AND is_active',
            [$username],
        );

        return $this->realms->client($issuer ?: $this->realms->primaryIssuer());
    }

    public function loadUserByIdentifier(string $identifier): Account
    {
        try {
            $session = $this->requests->getSession();
            $saved = $session->get(KeycloakClient::SESSION, []);
            $identity = $this->realms->client($saved['issuer'] ?? '')->resume($session);
        } catch (AuthenticationException $error) {
            throw new UserNotFoundException('The timetable session has expired.', previous: $error);
        }
        $account = $this->loadKeycloakAccount($identity);
        if ($account->username !== $identifier) {
            throw new UserNotFoundException('The timetable account has changed.');
        }

        return $account;
    }

    public function loadKeycloakAccount(array $identity): Account
    {
        if ($this->databaseUrl === '') {
            throw new UserNotFoundException('The timetable account database is unavailable.');
        }
        $row = $this->loadRecord('u.keycloak_issuer = ? AND u.keycloak_subject = ?', [$identity['issuer'], $identity['subject']]);
        if ($row === false) {
            throw new UserNotFoundException('This Keycloak identity has no matching timetable access.');
        }
        $type = AccountType::fromRecord($row);
        if ($identity['issuer'] !== $this->realms->accountIssuer($type)
            || !in_array($type->role(), $identity['roles'], true)
            || !$type->permitsKeycloakGroup($identity['groups'], $row['school_code'])) {
            throw new UserNotFoundException('This Keycloak identity has no matching timetable access.');
        }

        return $this->fromRecord($row);
    }

    public function markLogin(Account $account): void
    {
        $this->db->executeStatement('UPDATE users SET last_login_at = CURRENT_TIMESTAMP WHERE id = ?', [$account->id]);
    }

    private function loadRecord(string $condition, array $params): array|false
    {
        return $this->db->fetchAssociative(<<<SQL
            SELECT u.id, u.username, u.full_name, u.role,
                   u.faculty_employee_id, u.student_enrollment_number,
                   COALESCE(u.school_id, f.school_id) AS school_id, s.name AS school_name, s.code AS school_code,
                   (u.role = 'FACULTY' AND f.is_active AND f.school_id IS NOT NULL
                    AND (u.school_id IS NULL OR u.school_id = f.school_id)) AS can_view_school_timetables
            FROM users u
            LEFT JOIN faculty f ON f.employee_id = u.faculty_employee_id
            LEFT JOIN schools s ON s.id = COALESCE(u.school_id, f.school_id)
            WHERE $condition AND u.is_active
            SQL, $params);
    }

    private function fromRecord(array $row): Account
    {
        $row['can_view_school_timetables'] = (bool) $row['can_view_school_timetables'];

        return Account::fromApi($row);
    }

    public function refreshUser(UserInterface $user): Account
    {
        if (!$user instanceof Account) {
            throw new UnsupportedUserException();
        }

        return $this->loadUserByIdentifier($user->getUserIdentifier());
    }

    public function supportsClass(string $class): bool
    {
        return $class === Account::class;
    }
}
