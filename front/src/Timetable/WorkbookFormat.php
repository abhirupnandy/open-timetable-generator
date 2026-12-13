<?php

namespace App\Timetable;

use PhpOffice\PhpSpreadsheet\Cell\Coordinate;
use PhpOffice\PhpSpreadsheet\Cell\DataType;
use PhpOffice\PhpSpreadsheet\Cell\DataValidation;
use PhpOffice\PhpSpreadsheet\Reader\Xlsx as Reader;
use PhpOffice\PhpSpreadsheet\Spreadsheet;
use PhpOffice\PhpSpreadsheet\Worksheet\Worksheet;
use PhpOffice\PhpSpreadsheet\Writer\Xlsx as Writer;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpFoundation\StreamedResponse;

final readonly class WorkbookFormat
{
    public function __construct(#[Autowire('%kernel.project_dir%')] private string $directory)
    {
    }

    public function schema(string $kind = 'workbook'): array
    {
        return json_decode(file_get_contents($this->directory.'/config/'.$kind.'.json'), true, flags: JSON_THROW_ON_ERROR);
    }

    public static function issue(string $sheet, ?int $row, ?string $column, string $message): array
    {
        return compact('sheet', 'row', 'column', 'message');
    }

    public function parse(string $path, string $kind = 'workbook'): array
    {
        $reader = new Reader();
        $reader->setReadDataOnly(true);
        $reader->setReadEmptyCells(false);
        try {
            $book = $reader->load($path);
        } catch (\PhpOffice\PhpSpreadsheet\Exception|\ValueError) {
            return [[], [self::issue('(file)', null, null, 'Choose a valid .xlsx workbook.')]];
        }
        $lookup = [];
        foreach ($book->getWorksheetIterator() as $sheet) {
            $lookup[strtolower(trim($sheet->getTitle()))] = $sheet;
        }
        $records = $issues = [];
        $legacySubjects = false;
        try {
            foreach ($this->schema($kind) as $name => $schema) {
                $records[$name] = [];
                $sheet = $lookup[strtolower($name)] ?? null;
                if ($sheet === null) {
                    if (!$schema['optional']) {
                        $issues[] = self::issue($name, null, null, 'Sheet is missing.');
                    }
                    continue;
                }
                if ($sheet->getHighestDataRow() > 100001) {
                    $issues[] = self::issue($name, null, null, 'Use at most 100,000 data rows per sheet.');
                    continue;
                }
                $columns = [];
                foreach ($sheet->getRowIterator(1, 1)->current()->getCellIterator() as $cell) {
                    $header = preg_replace('/[\s-]+/', '_', strtolower(trim((string) $cell->getValue())));
                    if ($header !== '') {
                        $columns[$header] ??= $cell->getColumn();
                    }
                }
                if ($name === 'Assignments') {
                    $columns['faculty_employee_id'] ??= $columns['faculty_name'] ?? $columns['faculty'] ?? null;
                }
                if ($name === 'StudentMemberships') {
                    $columns['enrollment_number'] ??= $columns['student_code'] ?? null;
                }
                if ($name === 'Subjects') {
                    $legacySubjects = !isset($columns['school_code']);
                }
                $missing = [];
                foreach ($schema['columns'] as $column) {
                    if ($column['required'] && !isset($columns[$column['name']])) {
                        $missing[] = $column['name'];
                    }
                }
                if ($missing) {
                    $issues[] = self::issue($name, 1, null, 'Missing required columns '.implode(', ', $missing).'.');
                    continue;
                }
                if ($sheet->getHighestDataRow() < 2) {
                    continue;
                }
                foreach ($sheet->getRowIterator(2, $sheet->getHighestDataRow()) as $row) {
                    $raw = [];
                    $iterator = $row->getCellIterator();
                    $iterator->setIterateOnlyExistingCells(true);
                    foreach ($iterator as $cell) {
                        $value = $cell->getDataType() === DataType::TYPE_FORMULA ? $cell->getOldCalculatedValue() : $cell->getValue();
                        if ($value !== null && (is_bool($value) || trim((string) $value) !== '')) {
                            $raw[$cell->getColumn()] = $value;
                        }
                    }
                    if (!$raw) {
                        continue;
                    }
                    $index = $row->getRowIndex();
                    foreach ($schema['columns'] as $column) {
                        $field = $column['name'];
                        try {
                            $records[$name][$index][$field] = $this->convert($column, $raw[$columns[$field] ?? ''] ?? null);
                        } catch (\InvalidArgumentException $error) {
                            $issues[] = self::issue($name, $index, $field, $error->getMessage());
                        }
                    }
                }
            }
        } finally {
            $book->disconnectWorksheets();
        }
        if (!$issues && $legacySubjects) {
            $courses = array_column($records['Courses'], 'school_code', 'code');
            $groups = array_column($records['Groups'], 'course_code', 'code');
            $schools = [];
            foreach ($records['Assignments'] as $assignment) {
                $school = $courses[$groups[$assignment['group_code']] ?? ''] ?? null;
                if ($school !== null) {
                    $schools[$assignment['subject_code']][$school] = true;
                }
            }
            foreach ($records['Subjects'] as &$subject) {
                $owners = array_keys($schools[$subject['code']] ?? []);
                $subject['school_code'] = count($owners) === 1 ? $owners[0] : null;
            }
        }

        return [$records, $issues];
    }

    private function convert(array $column, mixed $value): mixed
    {
        if ($value === null) {
            return $column['required'] ? throw new \InvalidArgumentException('This value is required.') : $column['default'];
        }
        $text = is_bool($value) ? ($value ? 'true' : 'false') : trim((string) $value);
        $choice = strtoupper(str_replace([' ', '-'], '_', $text));
        $choices = $column['choices'];
        $number = is_numeric($text) ? (float) $text : NAN;

        return match ($column['kind']) {
            'secret' => is_string($value) && strlen($value) <= $column['max_length'] ? $value
                : throw new \InvalidArgumentException('Enter the password as text.'),
            'int' => is_finite($number) && floor($number) === $number && $number <= 2147483647
                && $number >= ($column['min_value'] ?? -2147483648) ? (int) $number
                : throw new \InvalidArgumentException('Enter a whole number of at least '.($column['min_value'] ?? 0).'.'),
            'bool' => match (strtolower($text)) {
                'true', 'yes', 'y', '1', 'on' => true,
                'false', 'no', 'n', '0', 'off' => false,
                default => throw new \InvalidArgumentException('Enter TRUE or FALSE.'),
            },
            'enum' => in_array($choice, $choices, true) ? $choice
                : throw new \InvalidArgumentException('Choose '.implode(', ', $choices).'.'),
            'days' => $this->days($text, $choices),
            default => $column['max_length'] !== null && mb_strlen($text) > $column['max_length']
                ? throw new \InvalidArgumentException('Use at most '.$column['max_length'].' characters.') : $text,
        };
    }

    private function days(string $text, array $choices): ?array
    {
        $days = [];
        foreach (preg_split('/[,;]/', strtoupper($text), flags: PREG_SPLIT_NO_EMPTY) as $day) {
            $day = trim($day);
            if ($day === '') {
                continue;
            }
            $matches = array_values(array_filter($choices, static fn (string $choice) => str_starts_with($choice, $day)));
            if (strlen($day) < 3 || count($matches) !== 1) {
                throw new \InvalidArgumentException('Choose days from '.implode(', ', $choices).'.');
            }
            $days[] = $matches[0];
        }

        return $days ? array_values(array_intersect($choices, $days)) : null;
    }

    public function download(array $records, string $filename, string $kind = 'workbook'): Response
    {
        $book = new Spreadsheet();
        $instructions = $book->getActiveSheet();
        $instructions->setTitle('Instructions');
        self::row($instructions, 1, ['Sheet', 'Field', 'Description']);
        $instructionRow = 2;
        foreach ($this->schema($kind) as $schema) {
            self::row($instructions, $instructionRow++, [$schema['name'], null, $schema['description']]);
            $sheet = $book->createSheet()->setTitle($schema['name']);
            $columns = array_column($schema['columns'], 'name');
            self::row($sheet, 1, $columns);
            foreach ($schema['columns'] as $index => $column) {
                self::row($instructions, $instructionRow++, [
                    $schema['name'], $column['name'],
                    trim(($column['required'] ? 'Required. ' : '').
                        ($column['description'] ?: ($column['ref_sheet'] !== null ? 'See '.$column['ref_sheet'].'.' : ''))),
                ]);
                $letter = Coordinate::stringFromColumnIndex($index + 1);
                $sheet->getColumnDimension($letter)->setWidth(24);
                if (in_array($column['kind'], ['text', 'ref', 'secret'], true)) {
                    $sheet->getStyle($letter.':'.$letter)->getNumberFormat()->setFormatCode('@');
                }
                $choices = match ($column['kind']) {
                    'enum' => $column['choices'],
                    'bool' => ['TRUE', 'FALSE'],
                    default => [],
                };
                if ($choices) {
                    $sheet->getDataValidation($letter.'2')->setSqref($letter.'2:'.$letter.'100001')
                        ->setType(DataValidation::TYPE_LIST)->setFormula1('"'.implode(',', $choices).'"')
                        ->setAllowBlank(!$column['required'])->setShowDropDown(false);
                }
            }
            foreach (array_values($records[$schema['name']] ?? []) as $row => $record) {
                self::row($sheet, $row + 2, array_map(static fn (string $column) => $record[$column] ?? null, $columns));
            }
            $sheet->freezePane('A2');
        }
        $instructions->getColumnDimension('A')->setWidth(25);
        $instructions->getColumnDimension('B')->setWidth(28);
        $instructions->getColumnDimension('C')->setWidth(100);

        return self::response($book, $filename);
    }

    public static function row(Worksheet $sheet, int $row, array $values): void
    {
        foreach (array_values($values) as $index => $value) {
            if ($value === null) {
                continue;
            }
            $address = [$index + 1, $row];
            if (is_string($value)) {
                $sheet->setCellValueExplicit($address, $value, DataType::TYPE_STRING);
            } else {
                $sheet->setCellValue($address, $value);
            }
        }
    }

    public static function response(Spreadsheet $book, string $filename): Response
    {
        return new StreamedResponse(static function () use ($book): void {
            try {
                (new Writer($book))->save('php://output');
            } finally {
                $book->disconnectWorksheets();
            }
        }, headers: [
            'Content-Type' => 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'Content-Disposition' => 'attachment; filename="'.$filename.'"',
            'Cache-Control' => 'private, no-store',
            'X-Content-Type-Options' => 'nosniff',
        ]);
    }
}
