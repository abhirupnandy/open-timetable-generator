<?php

namespace App\Timetable;

use Symfony\Component\DependencyInjection\Attribute\Autowire;

final readonly class WorkbookSeeder
{
    private const PROFILES = [
        ['LECTURE', 'ONLINE', 'PROFESSOR', 'ANY', [null], 1, false],
        ['LAB', 'IN_PERSON', 'PHD_SCHOLAR', 'MORNING', ['COMPUTER_LAB', 'SPECIAL_LAB'], 2, false],
        ['TUTORIAL', 'EITHER', 'ASSOCIATE_PROFESSOR', 'AFTERNOON', ['CLASSROOM'], 1, true],
        ['LECTURE', 'IN_PERSON', 'ASSISTANT_PROFESSOR', 'EVENING', ['LECTURE_HALL'], 1, false],
        ['TUTORIAL', 'IN_PERSON', 'PROFESSOR', 'ANY', ['CLASSROOM'], 1, false],
        ['LAB', 'EITHER', 'ASSISTANT_PROFESSOR', 'AFTERNOON', ['SPECIAL_LAB', 'COMPUTER_LAB'], 2, false],
    ];

    public function __construct(
        private WorkbookData $workbook,
        #[Autowire('%kernel.project_dir%')] private string $directory,
    ) {
    }

    public function fields(): array
    {
        return json_decode(file_get_contents($this->directory.'/config/workbook_seed.json'), true, flags: JSON_THROW_ON_ERROR);
    }

    public function seed(array $values, ?\Closure $synchronize = null): array
    {
        $issues = [];
        foreach ($this->fields() as $key => $field) {
            $value = $values[$key] ?? $field['default'];
            $valid = $field['type'] === 'integer'
                ? is_int($value) && $value >= $field['minimum'] && $value <= $field['maximum']
                : is_string($value) && preg_match('/'.$field['pattern'].'/D', $value);
            if (!$valid) {
                $issues[] = WorkbookFormat::issue('Sample data', null, $field['title'], 'Enter a value in the displayed range or format.');
            }
            $values[$key] = $value;
        }
        if ($issues) {
            return ['ok' => false, 'issues' => $issues];
        }
        $rows = [];
        $schools = array_map(static fn (int $i) => sprintf('%s-S%02d', $values['prefix'], $i), range(1, $values['schools']));
        $capacity = max(1, $values['students_per_group']);
        $rooms = ['LECTURE_HALL' => max($capacity, 80), 'CLASSROOM' => max($capacity, 30),
            'COMPUTER_LAB' => max(intdiv($capacity + 1, 2), 30), 'SPECIAL_LAB' => max(intdiv($capacity + 1, 2), 20)];
        $profile = $day = 0;
        $days = ['MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY'];
        $contract = json_decode(file_get_contents($this->directory.'/config/timetable_settings.json'), true, flags: JSON_THROW_ON_ERROR);
        $caps = $contract['defaults']['hard']['faculty_weekly_cap']['hours'];
        foreach ($schools as $index => $school) {
            $course = $school.'-C1';
            $rows['Schools'][] = ['code' => $school, 'name' => $values['prefix'].' School '.($index + 1)];
            $rows['Courses'][] = ['code' => $course, 'name' => "$school Programme", 'school_code' => $school,
                'duration_years' => 3, 'total_semesters' => 6];
            [$groups, $batches] = $this->groups($rows, $school, $course, $values);
            foreach ($rooms as $type => $seats) {
                $rows['Rooms'][] = ['code' => "$school-$type", 'name' => "$school ".ucwords(strtolower(str_replace('_', ' ', $type))),
                    'room_type' => $type, 'capacity' => $seats, 'school_code' => $school,
                    'is_shared' => $index === 0 && $type === 'LECTURE_HALL'];
            }
            if (count($schools) > 1) {
                $rows['RoomAllocations'][] = ['room_code' => "$school-CLASSROOM",
                    'school_code' => $schools[($index + 1) % count($schools)]];
            }
            if ($values['subjects_per_school'] >= 4) {
                $profile = 0;
            }
            for ($subjectNumber = 1; $subjectNumber <= $values['subjects_per_school']; ++$subjectNumber) {
                [$kind, $mode, $designation, $preference, $types, $duration, $shared] = self::PROFILES[$profile++ % count(self::PROFILES)];
                $subject = sprintf('%s-SUB%02d', $school, $subjectNumber);
                $rows['Subjects'][] = ['code' => $subject, 'name' => "$school ".ucfirst(strtolower($kind))." $subjectNumber",
                    'school_code' => $shared ? null : $school, 'subject_type' => $kind];
                $sessions = $values['sessions_per_subject'];
                $targets = $kind === 'LAB' ? $batches : $groups;
                $targetSets = array_chunk($targets, max(1, intdiv($caps[$designation], $sessions * $duration)));
                $roomIndex = 0;
                foreach ($targetSets as $instructor => $targetSet) {
                    $faculty = sprintf('%s-F%02d-%02d', $school, $subjectNumber, $instructor + 1);
                    $rows['Faculty'][] = ['employee_id' => $faculty, 'name' => "$school Instructor $subjectNumber.".($instructor + 1),
                        'email' => strtolower($faculty).'@example.test', 'school_code' => $school, 'designation' => $designation,
                        'time_preference' => $preference, 'preferred_day_off' => $days[$day++ % count($days)]];
                    foreach ($targetSet as $target) {
                        $rows['Assignments'][] = ['subject_code' => $subject, 'group_code' => $target, 'faculty_employee_id' => $faculty,
                            'sessions_per_week' => $sessions, 'duration_periods' => $duration, 'mode' => $mode,
                            'required_room_type' => $types[$roomIndex++ % count($types)]];
                    }
                }
            }
        }

        $result = $this->workbook->save($rows, false, $synchronize);
        if ($synchronize !== null && $result['ok']) {
            $result['counts']['KeycloakSchools'] = count($schools);
        }

        return $result;
    }

    private function groups(array &$rows, string $school, string $course, array $values): array
    {
        $groups = $batches = [];
        $students = $values['students_per_group'];
        $sizes = $students >= 2 ? [intdiv($students + 1, 2), intdiv($students, 2)] : [$students];
        for ($number = 1; $number <= $values['groups_per_school']; ++$number) {
            $groups[] = $group = sprintf('%s-G%02d', $school, $number);
            $rows['Groups'][] = ['code' => $group, 'name' => "$school Group $number", 'group_type' => 'GROUP',
                'course_code' => $course, 'capacity' => max($students, 1)];
            $student = 0;
            foreach ($sizes as $index => $size) {
                $batchNumber = $index + 1;
                $batches[] = $batch = "$group-B$batchNumber";
                $rows['Groups'][] = ['code' => $batch, 'name' => "$school Group $number Batch $batchNumber",
                    'group_type' => 'BATCH', 'course_code' => $course, 'parent_group_code' => $group, 'capacity' => max($size, 1)];
                for ($member = 0; $member < $size; ++$member) {
                    $enrollment = sprintf('%s-E%03d', $group, ++$student);
                    $rows['StudentMemberships'][] = ['enrollment_number' => $enrollment, 'group_code' => $batch,
                        'name' => "$group Student $student", 'email' => "$enrollment@example.test"];
                }
            }
        }

        return [$groups, $batches];
    }
}
