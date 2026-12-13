<?php

namespace App\Timetable;

final class WeekLayout
{
    public static function relatedGroups(string $entity, array $parents): array
    {
        $related = self::ancestors($entity, $parents);
        foreach (array_keys($parents) as $code) {
            if (isset(self::ancestors((string) $code, $parents)[$entity])) {
                $related[$code] = true;
            }
        }

        return $related;
    }

    public static function ancestors(string $code, array $parents): array
    {
        $ancestors = [];
        while ($code !== null && !isset($ancestors[$code])) {
            $ancestors[$code] = true;
            $code = $parents[$code] ?? null;
        }

        return $ancestors;
    }

    /** Arrange a day's sessions in non-overlapping lanes in start-period order. */
    public static function placements(array $entries): array
    {
        usort($entries, static fn (array $a, array $b) =>
            [$a['start_period'], -$a['end_period']] <=> [$b['start_period'], -$b['end_period']]);
        $placements = [];
        $ends = [];
        foreach ($entries as $entry) {
            $lane = 0;
            while (isset($ends[$lane]) && $ends[$lane] >= $entry['start_period']) {
                ++$lane;
            }
            $ends[$lane] = $entry['end_period'];
            $placements[] = [$lane, $entry];
        }

        return $placements;
    }
}
