<?php

namespace App\Security;

use Symfony\Component\Security\Core\User\UserInterface;

final readonly class Account implements UserInterface
{
    public const ROLES = [
        'ADMIN' => 'Administrator',
        'COORDINATOR' => 'Coordinator',
        'FACULTY' => 'Faculty',
        'STUDENT' => 'Student',
    ];

    public function __construct(
        public int $id,
        public string $username,
        public string $fullName,
        public string $role,
        public ?int $schoolId,
        public ?string $schoolName,
        public bool $canViewSchoolTimetables = false,
        public ?string $facultyCode = null,
        public ?string $studentEnrollment = null,
    ) {
    }

    public static function fromApi(array $data): self
    {
        return new self(
            $data['id'], $data['username'], $data['full_name'], $data['role'],
            $data['school_id'], $data['school_name'],
            $data['can_view_school_timetables'] ?? false,
            $data['faculty_employee_id'] ?? null,
            $data['student_enrollment_number'] ?? null,
        );
    }

    public function getUserIdentifier(): string
    {
        return $this->username;
    }

    public function getRoles(): array
    {
        return ['ROLE_'.$this->role];
    }

    public function getDisplayName(): string
    {
        return $this->fullName ?: $this->username;
    }

    #[\Deprecated]
    public function eraseCredentials(): void
    {
    }
}
