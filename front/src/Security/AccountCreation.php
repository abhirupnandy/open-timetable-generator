<?php

namespace App\Security;

use App\Timetable\RecordCleanup;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\Exception\UniqueConstraintViolationException;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Security\Core\Authentication\Token\Storage\TokenStorageInterface;
use Symfony\Component\Security\Core\Authorization\AuthorizationCheckerInterface;

final readonly class AccountCreation
{
    public function __construct(
        private Connection $db,
        private KeycloakAccountGateway $keycloak,
        private KeycloakRealms $realms,
        private AuthorizationCheckerInterface $authorization,
        private TokenStorageInterface $tokens,
    ) {
    }

    public function create(
        #[\SensitiveParameter] array $rows,
        #[\SensitiveParameter] string $administratorPassword,
    ): int {
        if (!$this->authorization->isGranted(PortalVoter::ACCOUNT_CREATE)) {
            throw new AccessDeniedHttpException();
        }
        /** @var Account $actor */
        $actor = $this->tokens->getToken()->getUser();
        if (!$rows || count($rows) > 250) {
            throw new UnprocessableEntityHttpException('Provide between 1 and 250 accounts.');
        }
        $created = [];
        $tokens = [];
        try {
            $this->db->transactional(function () use ($rows, $administratorPassword, $actor, &$created, &$tokens): void {
                $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [RecordCleanup::SCHEDULING_LOCK]);
                $accounts = [];
                $names = [];
                foreach ($rows as $index => $row) {
                    try {
                        $plan = $this->plan($row, $actor);
                        $name = mb_strtolower($plan['local']['username']);
                        if (isset($names[$name]) || $this->db->fetchOne('SELECT id FROM users WHERE LOWER(username) = LOWER(?)', [$name])) {
                            throw new ConflictHttpException('That username already exists in the timetable or in this import.');
                        }
                        $names[$name] = true;
                        $accounts[$index] = $plan;
                    } catch (HttpExceptionInterface $error) {
                        throw $this->rowError($index, $error);
                    }
                }
                foreach ($accounts as $index => $plan) {
                    $issuer = $plan['issuer'];
                    try {
                        $token = $this->accessToken($tokens, $plan['privileged'], $actor, $administratorPassword);
                        $subject = $this->keycloak->create(
                            $issuer, $token, $plan['remote'], $plan['groups'], $rows[$index]['password'],
                        );
                        $created[] = [$issuer, $subject, $plan['privileged']];
                        $this->keycloak->verifyGroups($issuer, $token, $subject, $plan['groups']);
                        $this->db->insert('users', $plan['local'] + [
                            'keycloak_issuer' => $issuer,
                            'keycloak_subject' => $subject,
                            'password_hash' => '!',
                            'created_at' => $plan['local']['updated_at'],
                        ]);
                    } catch (HttpExceptionInterface $error) {
                        throw $this->rowError($index, $error);
                    }
                }
            });
        } catch (\Throwable $error) {
            foreach (array_reverse($created) as [$issuer, $subject, $privileged]) {
                try {
                    $token = $this->accessToken($tokens, $privileged, $actor, $administratorPassword);
                    $this->keycloak->undoCreate($issuer, $token, $subject);
                } catch (HttpExceptionInterface) {
                    $this->keycloak->reportPendingCleanup($issuer, $subject);
                }
            }
            if ($error instanceof UniqueConstraintViolationException) {
                throw new ConflictHttpException('A timetable username or Keycloak identity was linked concurrently.', $error);
            }
            throw $error;
        }

        return count($rows);
    }

    private function accessToken(
        #[\SensitiveParameter] array &$tokens,
        bool $privileged,
        Account $actor,
        #[\SensitiveParameter] string $administratorPassword,
    ): string {
        $key = $privileged ? 'administrator' : 'service';
        if (($tokens[$key]['expires'] ?? 0) <= time() + 10) {
            if ($privileged) {
                $subject = $this->db->fetchOne('SELECT keycloak_subject FROM users WHERE id = ? AND is_active', [$actor->id]);
                if (!is_string($subject) || $subject === '') {
                    throw new UnprocessableEntityHttpException('The timetable administrator has no linked Keycloak account.');
                }
                $tokens[$key] = $this->keycloak->masterToken($actor->username, $subject, $administratorPassword);
            } else {
                $tokens[$key] = $this->keycloak->appToken();
            }
        }

        return $tokens[$key]['value'];
    }

    private function plan(#[\SensitiveParameter] array $row, Account $actor): array
    {
        $type = AccountType::tryFrom((string) ($row['account_type'] ?? ''));
        $username = trim((string) ($row['username'] ?? ''));
        $name = trim((string) ($row['full_name'] ?? ''));
        $password = $row['password'] ?? null;
        if ($type === null || $username === '' || mb_strlen($username) > 100 || mb_strlen($name) > 150
            || !is_string($password) || $password === '' || strlen($password) > 1024) {
            throw new UnprocessableEntityHttpException('Enter an account type, a valid username, and a password.');
        }
        $global = $type === AccountType::GlobalAdmin;
        $privileged = $type->role() === 'ADMIN';
        if ($privileged && !$this->authorization->isGranted(PortalVoter::GLOBAL_ADMIN)) {
            throw new AccessDeniedHttpException('Only a global administrator can create administrator accounts.');
        }
        $issuer = $this->realms->accountIssuer($type);
        if ($issuer === '' || ($global && $issuer === $this->realms->primaryIssuer())) {
            throw new UnprocessableEntityHttpException('Configure the master Keycloak realm before creating global accounts.');
        }
        $school = $global ? null : $this->resolveSchool($row);
        $facultyCode = null;
        $studentNumber = null;
        $email = trim((string) ($row['email'] ?? ''));
        if ($type === AccountType::Faculty) {
            $facultyCode = trim((string) ($row['faculty_employee_id'] ?? ''));
            $faculty = $this->db->fetchAssociative('SELECT f.email, f.name, s.id, s.code FROM faculty f
                JOIN schools s ON s.id = f.school_id WHERE f.employee_id = ?', [$facultyCode]);
            if ($faculty === false || ($school !== null && $school['id'] !== $faculty['id'])) {
                throw new UnprocessableEntityHttpException('Select a faculty member in the selected school.');
            }
            $school = $faculty;
            $email = $email ?: $faculty['email'];
            $name = $name ?: $faculty['name'];
        } elseif ($type === AccountType::Student) {
            $studentNumber = trim((string) ($row['student_enrollment_number'] ?? ''));
            if ($studentNumber === '' || mb_strlen($studentNumber) > 50) {
                throw new UnprocessableEntityHttpException('Enter a valid student enrollment number.');
            }
            $student = $this->db->fetchAssociative('SELECT id, name, email FROM students WHERE enrollment_number = ?', [$studentNumber]);
            if ($student !== false) {
                $memberships = $this->db->fetchAllAssociative('SELECT DISTINCT s.id, s.code FROM student_group_memberships m
                    JOIN academic_groups g ON g.id = m.academic_group_id JOIN courses c ON c.id = g.course_id
                    JOIN schools s ON s.id = c.school_id WHERE m.student_id = ? AND g.is_active', [$student['id']]);
                if ($school === null && count($memberships) === 1) {
                    $school = $memberships[0];
                }
                if ($memberships && $school !== null && !in_array($school['id'], array_column($memberships, 'id'), true)) {
                    throw new UnprocessableEntityHttpException('Select a school from the student’s roster memberships.');
                }
                $email = $email ?: ($student['email'] ?? '');
                $name = $name ?: ($student['name'] ?? '');
            }
        }
        if (!$global && $school === null) {
            throw new UnprocessableEntityHttpException('Select the school for this account.');
        }
        if ($actor->schoolId !== null && ($school['id'] ?? null) !== $actor->schoolId) {
            throw new AccessDeniedHttpException('You can create accounts only for your own school.');
        }
        if (!$global && ($email === '' || $name === '')) {
            throw new UnprocessableEntityHttpException('Enter a full name and email to activate Keycloak sign-in.');
        }
        if ($email !== '' && (strlen($email) > 254 || !filter_var($email, FILTER_VALIDATE_EMAIL))) {
            throw new UnprocessableEntityHttpException('Enter a valid email address.');
        }
        $groups = ['/'.$type->value];
        if ($school !== null) {
            $groups[] = '/schools/'.$school['code'].($type === AccountType::SchoolAdmin ? '/school-admins' : '/accounts');
        }
        $active = (bool) ($row['is_active'] ?? true);
        [$first, $last] = array_pad(preg_split('/\s+/', $name, 2), 2, '');
        $remote = ['username' => $username, 'enabled' => $active];
        if ($name !== '') {
            $remote += ['firstName' => $first, 'lastName' => $last ?: $first];
        }
        if ($email !== '') {
            $remote['email'] = $email;
        }

        return [
            'privileged' => $privileged,
            'issuer' => $issuer,
            'groups' => $groups,
            'remote' => $remote,
            'local' => [
                'username' => $username, 'full_name' => $name, 'role' => $type->role(),
                'school_id' => $school['id'] ?? null, 'faculty_employee_id' => $facultyCode,
                'student_enrollment_number' => $studentNumber, 'is_active' => $active ? 'true' : 'false',
                'updated_at' => (new \DateTimeImmutable())->format(DATE_ATOM),
            ],
        ];
    }

    private function resolveSchool(array $row): ?array
    {
        if (!empty($row['school_code'])) {
            $school = $this->db->fetchAssociative('SELECT id, code FROM schools WHERE code = ?', [trim($row['school_code'])]);
        } elseif (!empty($row['school_id'])) {
            $school = $this->db->fetchAssociative('SELECT id, code FROM schools WHERE id = ?', [$row['school_id']]);
        } else {
            return null;
        }

        return $school ?: throw new UnprocessableEntityHttpException('The selected school does not exist.');
    }

    private function rowError(int $row, HttpExceptionInterface $error): HttpExceptionInterface
    {
        if ($row < 2) {
            return $error;
        }

        return new \Symfony\Component\HttpKernel\Exception\HttpException(
            $error->getStatusCode(), 'Accounts row '.$row.' · '.$error->getMessage(), $error,
        );
    }
}
