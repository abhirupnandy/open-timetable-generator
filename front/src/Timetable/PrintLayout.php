<?php

namespace App\Timetable;

final class PrintLayout
{
    private const LANES_PER_PRINT_ROW = 4;

    public function build(array $result, string $by, ?string $wanted): array
    {
        $entries = $result['entries'] ?? [];
        $parents = $result['group_parents'] ?? [];
        $calendar = $result['calendar'] ?? [];
        $periods = $calendar['periods'] ?? [];
        if ($periods === [] && $entries !== []) {
            foreach (range(1, max(array_column($entries, 'end_period'))) as $number) {
                $periods[] = ['number' => $number];
            }
        }
        $numbers = array_column($periods, 'number');
        $lunch = in_array($calendar['lunch_after_period'] ?? null, $numbers, true)
            ? $calendar['lunch_after_period'] : null;
        $days = $calendar['days'] ?? [];
        if ($days === []) {
            $days = array_values(array_intersect(
                ['MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY', 'SUNDAY'],
                array_column($entries, 'day'),
            ));
        }

        $sheets = [];
        foreach ($this->entities($entries, $by, $parents) as $key => [$title, $subtitle]) {
            $key = (string) $key;
            if ($wanted !== null && $key !== $wanted) {
                continue;
            }
            $related = $by === 'group' ? WeekLayout::relatedGroups($key, $parents) : [];
            $byDay = [];
            foreach ($entries as $entry) {
                $matches = match ($by) {
                    'faculty' => $key === $this->facultyKey($entry),
                    'room' => isset($entry['room']) && $key === (string) $entry['room'],
                    'group' => isset($related[$entry['group_code']])
                        || array_intersect_key($related, array_flip($entry['attending_group_codes'] ?? [])),
                };
                if ($matches) {
                    $byDay[$entry['day']][] = $entry;
                }
            }
            $blocks = $this->blocks($calendar, $key, $related);
            $rows = [];
            $weekly = 0;
            foreach ($days as $day) {
                $slots = $byDay[$day] ?? [];
                $busy = [];
                $bands = [[]];
                foreach (WeekLayout::placements($slots) as [$lane, $entry]) {
                    foreach (range($entry['start_period'], $entry['end_period']) as $number) {
                        $busy[$number] = true;
                        $bands[intdiv($lane, self::LANES_PER_PRINT_ROW)][$number][$entry['session_id']] = $entry;
                    }
                }
                $load = count($busy);
                $weekly += $load;
                foreach ($bands as $band => $sessions) {
                    $rows[] = [
                        'day' => ucfirst(strtolower($day)),
                        'band' => $band,
                        'load' => $load,
                        'cells' => $this->cells(
                            $numbers, $lunch, $sessions, $band === 0 ? ($blocks[$day] ?? []) : [], $busy,
                        ),
                    ];
                }
            }
            $sheets[] = [
                'title' => $title, 'key' => $key, 'subtitle' => $subtitle,
                'sessions' => array_sum(array_map('count', $byDay)),
                'rows' => $rows, 'weekly' => $weekly,
            ];
        }

        return ['sheets' => $sheets, 'periods' => $periods, 'lunch' => $lunch, 'mode' => $by];
    }

    private function cells(array $numbers, ?int $lunch, array $sessions, array $blocks, array $busy): array
    {
        $cells = [];
        $printed = [];
        $count = count($numbers);
        for ($i = 0; $i < $count;) {
            $number = $numbers[$i];
            $entries = $sessions[$number] ?? [];
            $span = 1;
            if ($entries !== []) {
                $ids = array_keys($entries);
                while ($i + $span < $count && $numbers[$i + $span - 1] !== $lunch
                    && array_keys($sessions[$numbers[$i + $span]] ?? []) === $ids
                ) {
                    ++$span;
                }
            }
            $content = [];
            foreach ($entries as $id => $entry) {
                $content[] = [
                    'entry' => $entry,
                    'continued' => isset($printed[$id]),
                    'faculty' => $this->facultyLabel($entry),
                ];
                $printed[$id] = true;
            }
            $cells[] = [
                'span' => $span,
                'content' => $content,
                'block' => empty($busy[$number]) ? $blocks[$number] ?? null : null,
                'color' => $content === [] ? null : self::COLORS[crc32(reset($entries)['subject']) % count(self::COLORS)],
            ];
            if ($numbers[$i + $span - 1] === $lunch) {
                $cells[] = ['span' => 1, 'lunch' => true];
            }
            $i += $span;
        }

        return $cells;
    }

    private const COLORS = [
        '#dcebfa', '#e2f0d9', '#fce4d6', '#ede2f6', '#fff2cc', '#d9f2f2',
        '#f8dce6', '#e7e6e6', '#ddebf7', '#e2efda', '#fbe5d6', '#e4dfec',
    ];

    private function facultyKey(array $entry): string
    {
        return (string) (($entry['faculty_code'] ?? '') ?: $entry['faculty']);
    }

    private function facultyLabel(array $entry): string
    {
        $designation = $entry['faculty_designation'] ?? '';
        $title = match ($designation) {
            'PROFESSOR' => 'Prof.',
            'ASSOCIATE_PROFESSOR' => 'Assoc. Prof.',
            'ASSISTANT_PROFESSOR' => 'Asst. Prof.',
            'PHD_SCHOLAR' => 'PhD Scholar',
            default => ucwords(strtolower(str_replace('_', ' ', $designation))),
        };

        return $title === '' ? $entry['faculty'] : $entry['faculty'].' ('.$title.')';
    }

    private function entities(array $entries, string $by, array $parents): array
    {
        $entities = [];
        if ($by === 'group') {
            foreach (array_keys($parents) as $code) {
                $entities[$code] = [(string) $code, ''];
            }
        }
        foreach ($entries as $entry) {
            switch ($by) {
                case 'group':
                    $code = $entry['group_code'];
                    $entities[$code] = [(string) $code, $this->subtitle($entry['group_name'], $entry['school'] ?? '')];
                    foreach ($entry['attending_group_codes'] ?? [] as $attending) {
                        $entities[$attending] ??= [$attending, ''];
                    }
                    break;
                case 'faculty':
                    $key = $this->facultyKey($entry);
                    $entities[$key] ??= [$this->facultyLabel($entry), $this->subtitle($key, $entry['school'] ?? '')];
                    break;
                case 'room':
                    if (isset($entry['room'])) {
                        $entities[$entry['room']] = [(string) $entry['room'], ''];
                    }
                    break;
            }
        }
        if ($by === 'faculty') {
            uasort($entities, static fn (array $a, array $b) => strcasecmp($a[0], $b[0]));
        } else {
            ksort($entities, SORT_STRING);
        }

        return $entities;
    }

    private function blocks(array $calendar, string $key, array $related): array
    {
        $blocks = [];
        foreach ($calendar['blocked_slots'] ?? [] as $block) {
            $blocks[$block['day']][$block['period']] = ($block['label'] ?? '') ?: 'Blocked';
        }
        foreach ($calendar['group_blocked_slots'] ?? [] as $block) {
            $code = $block['group_code'];
            if (isset($related[$code])) {
                $name = ($block['label'] ?? '') ?: 'Blocked';
                $blocks[$block['day']][$block['period']] ??= $code === $key ? $name : "$name ($code)";
            }
        }

        return $blocks;
    }

    private function subtitle(string ...$parts): string
    {
        return implode(' · ', array_filter($parts, static fn (string $part): bool => $part !== ''));
    }
}
