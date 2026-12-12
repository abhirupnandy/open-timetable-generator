<?php

namespace App\Security;

enum AccountType: string
{
    case GlobalAdmin = 'global-admins';
    case SchoolAdmin = 'school-admins';
    case Coordinator = 'coordinators';
    case Faculty = 'faculty';
    case Student = 'students';

    public function label(): string
    {
        return match ($this) {
            self::GlobalAdmin => 'Global admins',
            self::SchoolAdmin => 'School admins',
            self::Coordinator => 'Coordinators',
            self::Faculty => 'Faculty',
            self::Student => 'Students',
        };
    }

    public function role(): string
    {
        return match ($this) {
            self::GlobalAdmin, self::SchoolAdmin => 'ADMIN',
            self::Coordinator => 'COORDINATOR',
            self::Faculty => 'FACULTY',
            self::Student => 'STUDENT',
        };
    }

    public function requiresSchool(): bool
    {
        return $this === self::SchoolAdmin || $this === self::Coordinator;
    }

    public static function fromRecord(array $account): self
    {
        return match ($account['role']) {
            'ADMIN' => $account['school_id'] === null ? self::GlobalAdmin : self::SchoolAdmin,
            'COORDINATOR' => self::Coordinator,
            'FACULTY' => self::Faculty,
            'STUDENT' => self::Student,
        };
    }
}
