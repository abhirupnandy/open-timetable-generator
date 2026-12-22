<?php

namespace App\Form;

use Symfony\Component\HttpFoundation\InputBag;

final class TimetableSettings
{
    public const DAYS = ['MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY'];

    public static function readCalendar(InputBag $form): array
    {
        $calendar = $form->all('calendar');
        $periods = [];
        foreach (self::rows($calendar['periods'] ?? []) as $period) {
            $periods[] = [
                'number' => count($periods) + 1,
                'start' => self::text($period['start'] ?? ''),
                'end' => self::text($period['end'] ?? ''),
            ];
        }
        $blocks = [];
        foreach (self::rows($calendar['blocked_slots'] ?? []) as $block) {
            $blocks[] = [
                'day' => self::text($block['day'] ?? ''),
                'period' => self::text($block['period'] ?? ''),
                'label' => self::text($block['label'] ?? ''),
            ];
        }
        $lunch = self::text($calendar['lunch_after_period'] ?? '');
        $staggeredLunch = self::text($calendar['staggered_lunch_period'] ?? '');

        return [
            'days' => self::strings($calendar['days'] ?? []),
            'lunch_after_period' => $lunch === '' ? null : (int) $lunch,
            'staggered_lunch_period' => $staggeredLunch === '' ? null : (int) $staggeredLunch,
            'periods' => $periods,
            'blocked_slots' => $blocks,
        ];
    }

    public static function readJointGroups(InputBag $form): array
    {
        $groups = [];
        foreach (self::rows($form->all('joint_groups')) as $row) {
            $members = array_map('trim', self::strings($row['members'] ?? []));
            if (in_array('', $members, true)) {
                throw new \InvalidArgumentException('Choose a group code for each attending group.');
            }
            $groups[] = [
                'group' => trim(self::text($row['group'] ?? '')),
                'members' => $members,
            ];
        }

        return $groups;
    }

    private static function rows(mixed $value): array
    {
        if (!is_array($value) || array_any($value, static fn ($row): bool => !is_array($row))) {
            throw new \InvalidArgumentException('The settings table is invalid.');
        }

        return $value;
    }

    private static function strings(mixed $value): array
    {
        if (!is_array($value)) {
            throw new \InvalidArgumentException('The settings table is invalid.');
        }

        return array_map(self::text(...), array_values($value));
    }

    private static function text(mixed $value): string
    {
        if (!is_string($value)) {
            throw new \InvalidArgumentException('The settings table is invalid.');
        }

        return $value;
    }
}
