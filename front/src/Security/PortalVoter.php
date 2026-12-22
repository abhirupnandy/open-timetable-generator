<?php

namespace App\Security;

use Symfony\Component\Security\Core\Authentication\Token\TokenInterface;
use Symfony\Component\Security\Core\Authorization\Voter\Vote;
use Symfony\Component\Security\Core\Authorization\Voter\Voter;

final class PortalVoter extends Voter
{
    public const TIMETABLE = 'PORTAL_TIMETABLE';
    public const SCHOOL_TIMETABLE = 'PORTAL_SCHOOL_TIMETABLE';
    public const STAFF = 'PORTAL_STAFF';
    public const GLOBAL_ADMIN = 'PORTAL_GLOBAL_ADMIN';
    public const ACCOUNT_CREATE = 'PORTAL_ACCOUNT_CREATE';
    public const ACCOUNT_DIRECTORY = 'PORTAL_ACCOUNT_DIRECTORY';
    public const RECORD_WRITE = 'PORTAL_RECORD_WRITE';
    public const ROOM_DELETE = 'PORTAL_ROOM_DELETE';

    protected function supports(string $attribute, mixed $subject): bool
    {
        if ($attribute === self::ACCOUNT_DIRECTORY) {
            return $subject === null || $subject instanceof AccountType;
        }
        if ($attribute === self::RECORD_WRITE) {
            return is_array($subject) && isset($subject['resource']);
        }
        if ($attribute === self::ROOM_DELETE) {
            return $subject === null || is_array($subject);
        }
        return $subject === null
            && in_array($attribute, [self::TIMETABLE, self::SCHOOL_TIMETABLE, self::STAFF, self::GLOBAL_ADMIN, self::ACCOUNT_CREATE], true);
    }

    protected function voteOnAttribute(string $attribute, mixed $subject, TokenInterface $token, ?Vote $vote = null): bool
    {
        $user = $token->getUser();
        if (!$user instanceof Account) {
            return false;
        }

        $globalAdmin = $user->role === 'ADMIN' && $user->schoolId === null;
        $staff = in_array($user->role, ['ADMIN', 'COORDINATOR'], true);

        return match ($attribute) {
            self::TIMETABLE => isset(Account::ROLES[$user->role]),
            self::SCHOOL_TIMETABLE => $user->role === 'FACULTY' && $user->canViewSchoolTimetables,
            self::STAFF => $staff,
            self::GLOBAL_ADMIN => $globalAdmin,
            self::ACCOUNT_CREATE => $user->role === 'ADMIN',
            self::ROOM_DELETE => $globalAdmin || (
                $user->role === 'ADMIN' && ($subject === null || ($subject['school_id'] ?? null) === $user->schoolId)
            ),
            self::ACCOUNT_DIRECTORY => $globalAdmin || ($user->schoolId !== null && match ($user->role) {
                'ADMIN' => $subject !== AccountType::GlobalAdmin,
                'COORDINATOR' => in_array($subject, [null, AccountType::Faculty, AccountType::Student], true),
                default => false,
            }),
            self::RECORD_WRITE => $globalAdmin || (
                $user->schoolId !== null && (
                    ($subject['resource'] === 'rooms'
                        && $user->role === 'ADMIN'
                        && (!isset($subject['row'])
                            || ($subject['row']['school_id'] ?? null) === $user->schoolId))
                    || ($staff
                        && !in_array($subject['resource'], ['schools', 'rooms'], true)
                        && ($subject['resource'] !== 'subjects' || !isset($subject['row'])
                            || ($subject['row']['school_id'] ?? null) === $user->schoolId))
                )
            ),
        };
    }
}
