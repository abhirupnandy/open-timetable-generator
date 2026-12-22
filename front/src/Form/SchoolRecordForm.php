<?php

namespace App\Form;

use App\Timetable\TimetableService;
use Symfony\Component\HttpFoundation\InputBag;

final readonly class SchoolRecordForm
{
    public const TABLES = [
        'schools' => ['Schools', ['code', 'name', 'is_active'], 'school'],
        'courses' => ['Courses', ['code', 'name', 'school_name'], 'course'],
        'groups' => ['Groups', ['code', 'name', 'course_name', 'group_type', 'capacity'], 'group'],
        'subjects' => ['Subjects', ['code', 'name', 'subject_type', 'school_name'], 'subject'],
        'faculty' => ['Faculty', ['employee_id', 'name', 'designation', 'email'], 'faculty member'],
        'rooms' => ['Rooms', ['code', 'name', 'room_type', 'capacity', 'school_name'], 'room'],
        'assignments' => ['Assignments', ['subject_name', 'academic_group_name', 'faculty_name', 'sessions_per_week'], 'assignment'],
    ];

    private const DAYS = ['MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY'];
    private const ROOM_TYPES = ['LECTURE_HALL', 'COMPUTER_LAB', 'SPECIAL_LAB', 'CLASSROOM'];

    public function __construct(private TimetableService $timetable)
    {
    }

    public function fields(string $resource): array
    {
        $identity = [
            'code' => ['label' => 'Code', 'max' => $resource === 'schools' ? 20 : ($resource === 'groups' ? 50 : 30)],
            'name' => ['label' => 'Name', 'max' => 150],
        ];
        $school = ['label' => 'School', 'ref' => 'schools'];
        $course = ['label' => 'Course', 'ref' => 'courses'];
        $roomType = ['label' => 'Room type', 'options' => self::ROOM_TYPES];
        $fields = match ($resource) {
            'schools' => $identity,
            'courses' => $identity + [
                'school_id' => $school,
                'duration_years' => ['label' => 'Duration in years', 'type' => 'number', 'default' => 4],
                'total_semesters' => ['label' => 'Total semesters', 'type' => 'number', 'default' => 8],
            ],
            'groups' => $identity + [
                'course_id' => $course,
                'group_type' => ['label' => 'Group type', 'options' => ['GROUP', 'BATCH'], 'default' => 'GROUP'],
                'parent_group_id' => ['label' => 'Parent group', 'ref' => 'groups', 'empty' => 'No parent group'],
                'capacity' => ['label' => 'Capacity', 'type' => 'number', 'empty' => ''],
            ],
            'subjects' => $identity + [
                'subject_type' => ['label' => 'Subject type', 'options' => ['LECTURE', 'LAB', 'TUTORIAL'], 'default' => 'LECTURE'],
                'school_id' => $school + ['empty' => 'Shared across schools'],
            ],
            'faculty' => [
                'employee_id' => ['label' => 'Employee ID', 'max' => 50],
                'name' => $identity['name'],
                'email' => ['label' => 'Email', 'type' => 'email', 'max' => 255],
                'school_id' => $school,
                'designation' => ['label' => 'Designation', 'options' => [
                    'ASSISTANT_PROFESSOR', 'ASSOCIATE_PROFESSOR', 'PROFESSOR', 'PHD_SCHOLAR',
                ]],
                'time_preference' => ['label' => 'Time preference', 'options' => ['ANY', 'MORNING', 'AFTERNOON', 'EVENING'], 'default' => 'ANY'],
                'preferred_day_off' => ['label' => 'Preferred day off', 'options' => self::DAYS, 'empty' => 'No preference'],
                'allowed_days' => ['label' => 'Allowed teaching days', 'type' => 'days', 'options' => self::DAYS],
            ],
            'rooms' => $identity + [
                'school_id' => $school + ['empty' => 'Unassigned'],
                'room_type' => $roomType,
                'capacity' => ['label' => 'Capacity', 'type' => 'number'],
                'is_shared' => ['label' => 'Shared room', 'type' => 'checkbox'],
            ],
            'assignments' => [
                'course_id' => $course,
                'academic_group_id' => ['label' => 'Group', 'ref' => 'groups'],
                'subject_id' => ['label' => 'Subject', 'ref' => 'subjects'],
                'faculty_id' => ['label' => 'Faculty member', 'ref' => 'faculty'],
                'sessions_per_week' => ['label' => 'Sessions per week', 'type' => 'number', 'default' => 3],
                'duration_periods' => ['label' => 'Duration in periods', 'type' => 'number', 'default' => 1],
                'mode' => ['label' => 'Delivery mode', 'options' => ['IN_PERSON', 'ONLINE', 'EITHER'], 'default' => 'IN_PERSON'],
                'required_room_type' => $roomType + ['empty' => 'No specific room type'],
                'allow_across_lunch' => ['label' => 'Allow sessions across lunch', 'type' => 'optional_bool', 'empty' => 'Use timetable setting'],
                'allow_during_staggered_lunch' => ['label' => 'Allow during staggered lunch period', 'type' => 'checkbox'],
            ],
        };
        $fields['is_active'] = ['label' => 'Active', 'type' => 'checkbox', 'default' => true];
        foreach ($fields as &$field) {
            $field['type'] ??= isset($field['ref']) ? 'ref' : (isset($field['options']) ? 'choice' : 'text');
        }

        return $fields;
    }

    public function references(array $fields): array
    {
        $references = [];
        foreach (array_unique(array_column($fields, 'ref')) as $resource) {
            $rows = $this->timetable->read('/'.$resource);
            usort($rows, static fn (array $left, array $right): int => strnatcasecmp($left['name'], $right['name']));
            $references[$resource] = $rows;
        }

        return $references;
    }

    public function submitted(array $fields, InputBag $form, ?int $schoolId): array
    {
        $values = $payload = $errors = [];
        foreach ($fields as $name => $field) {
            $type = $field['type'];
            $value = match ($type) {
                'days' => $form->all($name),
                'checkbox' => $form->getBoolean($name),
                default => trim($form->getString($name)),
            };
            if ($name === 'school_id' && $schoolId !== null) {
                $value = (string) $schoolId;
            }
            $values[$name] = $value;

            if (($value === '' || $value === []) && (isset($field['empty']) || $type === 'days')) {
                $payload[$name] = null;
                continue;
            }
            if ($value === '') {
                $errors[$name] = 'This field is required.';
                continue;
            }

            $converted = match ($type) {
                'number', 'ref' => filter_var($value, FILTER_VALIDATE_INT, ['options' => [
                    'min_range' => 1, 'max_range' => 2147483647,
                ]]) ?: null,
                'choice' => in_array($value, $field['options'], true) ? $value : null,
                'days' => array_values(array_filter($value, static fn (mixed $day): bool => in_array($day, $field['options'], true))),
                'optional_bool' => match ($value) { '1' => true, '0' => false, default => null },
                'email' => filter_var($value, FILTER_VALIDATE_EMAIL) ?: null,
                default => $value,
            };
            if ($converted === null || ($type === 'days' && count($converted) !== count($value))) {
                $errors[$name] = match ($type) {
                    'number' => 'Enter a positive whole number.',
                    'email' => 'Enter a valid email address.',
                    default => 'Choose a valid option.',
                };
            } elseif (isset($field['max']) && mb_strlen($value) > $field['max']) {
                $errors[$name] = sprintf('Use %d characters or fewer.', $field['max']);
            } else {
                $payload[$name] = $converted;
            }
        }

        return [$values, $payload, $errors];
    }
}
