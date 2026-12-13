<?php

namespace App\Timetable;

use PhpOffice\PhpSpreadsheet\Spreadsheet;
use PhpOffice\PhpSpreadsheet\Style\Fill;
use PhpOffice\PhpSpreadsheet\Worksheet\Worksheet;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;

final readonly class RunWorkbook
{
    private const EXPORTS = [
        'timetable_master.xlsx', 'timetable_by_day.xlsx', 'timetable_by_faculty.xlsx',
        'grid_by_group.xlsx', 'grid_by_faculty.xlsx', 'grid_by_room.xlsx',
    ];

    private const HEADERS = ['Session ID', 'Day', 'Start Period', 'End Period', 'Duration', 'Subject',
        'Course Code', 'Course Name', 'Academic Group Code', 'Academic Group Name', 'Faculty', 'Room', 'School'];

    public function __construct(private RunCatalog $catalog, private PrintLayout $layout)
    {
    }

    public function download(string $id, string $file): ?Response
    {
        if (!in_array($file, self::EXPORTS, true)) {
            return null;
        }
        $run = $this->catalog->read('/timetable/runs/'.$id, []);
        if ($run === null || $run['result'] === null) {
            throw new NotFoundHttpException('File not found.');
        }
        $result = $run['result'];
        $entries = $result['entries'] ?? [];
        $book = new Spreadsheet();
        $summary = $book->getActiveSheet()->setTitle('Summary');
        $this->header($summary, [$file, 'Sessions']);
        WorkbookFormat::row($summary, 2, ['Visible sessions', count($entries)]);

        if (preg_match('/^grid_by_(group|faculty|room)\.xlsx$/D', $file, $matches)) {
            $layout = $this->layout->build($result, $matches[1], null);
            foreach ($layout['sheets'] as $entity) {
                $this->grid($this->sheet($book, $entity['key']), $entity, $layout);
            }
        } elseif ($file === 'timetable_master.xlsx') {
            $this->listing($this->sheet($book, 'Master'), $entries);
        } else {
            $sets = [];
            foreach ($entries as $entry) {
                $name = $file === 'timetable_by_day.xlsx' ? $entry['day'] : ($entry['faculty_code'] ?? $entry['faculty']);
                $sets[$name][] = $entry;
            }
            foreach ($sets as $name => $rows) {
                $this->listing($this->sheet($book, (string) $name), $rows);
            }
        }
        if (in_array($file, ['timetable_by_faculty.xlsx', 'grid_by_faculty.xlsx'], true)) {
            $this->facultyStats($book, $result);
        }

        return WorkbookFormat::response($book, $file);
    }

    private function listing(Worksheet $sheet, array $entries): void
    {
        $this->header($sheet, self::HEADERS);
        foreach ($entries as $index => $entry) {
            WorkbookFormat::row($sheet, $index + 2, [
                $entry['session_id'], $entry['day'], $entry['start_period'], $entry['end_period'],
                $entry['end_period'] - $entry['start_period'] + 1, $entry['subject'],
                $entry['course_code'], $entry['course_name'], $entry['group_code'], $entry['group_name'],
                $entry['faculty'], $entry['room'] ?? 'ONLINE', $entry['school'] ?? '',
            ]);
        }
        $sheet->setAutoFilter('A1:M'.max(1, count($entries) + 1));
    }

    private function grid(Worksheet $sheet, array $entity, array $layout): void
    {
        $headers = ['Day'];
        foreach ($layout['periods'] as $period) {
            $headers[] = 'P'.$period['number'].(isset($period['start'], $period['end']) ? " {$period['start']}–{$period['end']}" : '');
            if ($period['number'] === $layout['lunch']) {
                $headers[] = 'Lunch';
            }
        }
        $headers[] = 'Load';
        $this->header($sheet, $headers);
        foreach ($entity['rows'] as $index => $row) {
            $line = $index + 2;
            WorkbookFormat::row($sheet, $line, [$row['band'] === 0 ? $row['day'] : '']);
            $column = 2;
            foreach ($row['cells'] as $cell) {
                $span = $cell['span'];
                $parts = array_map(static fn (array $content): string => implode("\n", [
                    $content['entry']['subject'], $content['entry']['group_code'], $content['faculty'],
                    $content['entry']['room'] ?? 'ONLINE',
                ]), $cell['content'] ?? []);
                $label = !empty($cell['lunch']) ? 'Lunch' : ($parts ? implode("\n\n", $parts) : ($cell['block'] ?? null));
                $address = [$column, $line];
                if ($label !== null) {
                    $sheet->setCellValueExplicit($address, (string) $label, \PhpOffice\PhpSpreadsheet\Cell\DataType::TYPE_STRING);
                }
                if ($span > 1) {
                    $sheet->mergeCells([$column, $line, $column + $span - 1, $line]);
                }
                $style = $sheet->getStyle($address);
                $style->getAlignment()->setWrapText(true)->setVertical('top');
                if (isset($cell['color'])) {
                    $style->getFill()->setFillType(Fill::FILL_SOLID)->getStartColor()->setRGB(substr($cell['color'], 1));
                }
                $column += $span;
            }
            if ($row['band'] === 0) {
                $sheet->setCellValue([$column, $line], $row['load']);
            }
            $sheet->getRowDimension($line)->setRowHeight(76);
        }
        WorkbookFormat::row($sheet, count($entity['rows']) + 2, ['Weekly load', $entity['weekly']]);
        $sheet->freezePane('B2');
    }

    private function facultyStats(Spreadsheet $book, array $result): void
    {
        $loads = $this->sheet($book, 'Faculty Load');
        $free = $this->sheet($book, 'Free Slots');
        $this->header($loads, ['Faculty', 'Employee ID', 'Weekly periods']);
        $this->header($free, ['Faculty', 'Employee ID', 'Day', 'Free periods']);
        $faculty = [];
        foreach ($result['entries'] ?? [] as $entry) {
            $code = $entry['faculty_code'] ?? $entry['faculty'];
            $faculty[$code]['name'] = $entry['faculty'];
            foreach (range($entry['start_period'], $entry['end_period']) as $period) {
                $faculty[$code]['busy'][$entry['day']][$period] = true;
            }
        }
        $loadRow = $freeRow = 2;
        $periods = array_column($result['calendar']['periods'] ?? [], 'number');
        foreach ($faculty as $code => $member) {
            WorkbookFormat::row($loads, $loadRow++, [$member['name'], (string) $code, array_sum(array_map('count', $member['busy']))]);
            foreach ($result['calendar']['days'] ?? [] as $day) {
                WorkbookFormat::row($free, $freeRow++, [$member['name'], (string) $code, $day,
                    implode(', ', array_diff($periods, array_keys($member['busy'][$day] ?? [])))]);
            }
        }
    }

    private function sheet(Spreadsheet $book, string $label): Worksheet
    {
        $name = trim(str_replace(['[', ']', '/', '\\', ':', '*', '?'], '-', $label), "' ") ?: 'Timetable';
        $name = mb_substr($name, 0, 31);
        $unique = $name;
        $index = 1;
        while (in_array(mb_strtolower($unique), array_map('mb_strtolower', $book->getSheetNames()), true)) {
            $suffix = ' '.++$index;
            $unique = mb_substr($name, 0, 31 - strlen($suffix)).$suffix;
        }

        return $book->createSheet()->setTitle($unique);
    }

    private function header(Worksheet $sheet, array $columns): void
    {
        WorkbookFormat::row($sheet, 1, $columns);
        $last = \PhpOffice\PhpSpreadsheet\Cell\Coordinate::stringFromColumnIndex(count($columns));
        $style = $sheet->getStyle('A1:'.$last.'1');
        $style->getFont()->setBold(true)->getColor()->setRGB('FFFFFF');
        $style->getFill()->setFillType(Fill::FILL_SOLID)->getStartColor()->setRGB('233956');
        $sheet->freezePane('A2');
        foreach (array_keys($columns) as $index) {
            $sheet->getColumnDimensionByColumn($index + 1)->setWidth(22);
        }
    }
}
