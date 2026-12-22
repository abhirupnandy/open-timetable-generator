<?php

namespace App\Timetable;

use Opis\JsonSchema\Errors\ErrorFormatter;
use Opis\JsonSchema\Validator;
use Symfony\Component\Filesystem\Filesystem;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;

final readonly class SettingsStore
{
    public function __construct(
        private Filesystem $filesystem,
        private string $projectRoot,
    ) {
    }

    public function payload(string $profile = 'saved'): \stdClass
    {
        $contract = $this->contract();
        $config = $profile === 'soai-sample' ? $contract->soai_sample : $this->current($contract);
        $enabled = [];
        $summary = ['Optional hard constraints:'];
        foreach ($config->hard as $key => $item) {
            if ($item->enabled) {
                $enabled[] = $key;
            }
            $summary[] = sprintf('  %-32s %s', $key, $item->enabled ? 'on' : 'off');
        }
        $summary[] = 'Flexible constraints:';
        foreach ($config->constraints as $key => $item) {
            if ($item->mode === 'hard') {
                $enabled[] = "constraints.$key (hard)";
            }
            $summary[] = rtrim(sprintf('  %-32s %-5s %s', $key, $item->mode,
                $item->mode === 'soft' ? 'weight='.$item->weight : ''));
        }
        $summary[] = 'Soft constraints:';
        foreach ($config->soft as $key => $item) {
            $summary[] = rtrim(sprintf('  %-32s %s', $key, $item->enabled
                ? 'on    weight='.$item->weight.' '.($contract->soft_constraint_ids->{$key} ?? '') : 'off'));
        }
        return (object) ['config' => $config, 'summary' => $summary, 'enabled_optional_hard_constraints' => $enabled];
    }

    public function save(?\stdClass $data, string $version): void
    {
        $path = $this->path();
        $lock = fopen($path.'.lock', 'c');
        if ($lock === false) {
            throw new \RuntimeException('Cannot open the timetable settings lock.');
        }
        try {
            if (!flock($lock, LOCK_EX)) {
                throw new \RuntimeException('Cannot lock timetable settings.');
            }
            $current = $this->current($this->contract());
            if (!hash_equals(hash('sha256', json_encode($current, JSON_THROW_ON_ERROR)), $version)) {
                throw new ConflictHttpException('The settings changed while this page was open. Reload before saving.');
            }
            $contract = $this->contract();
            $config = $data === null ? $contract->defaults : $this->merge($contract->defaults, $data);
            $result = (new Validator())->validate($config, $contract->schema);
            if ($result->hasError()) {
                throw new UnprocessableEntityHttpException(
                    implode('; ', (new ErrorFormatter())->formatFlat($result->error())),
                );
            }
            $this->validateCalendar($config);
            $this->validateJointGroups($config->joint_groups);
            $this->filesystem->dumpFile($path, json_encode($config, JSON_PRETTY_PRINT | JSON_THROW_ON_ERROR)."\n");
        } finally {
            fclose($lock);
        }
    }

    private function validateCalendar(\stdClass $config): void
    {
        $calendar = $config->calendar;
        $days = $calendar->days;
        if ($days === [] || count(array_unique($days)) !== count($days)) {
            throw new UnprocessableEntityHttpException('Select at least one teaching day and include each day once.');
        }
        $count = count($calendar->periods);
        if ($count === 0) {
            throw new UnprocessableEntityHttpException('Add at least one teaching period.');
        }
        $previousEnd = null;
        foreach ($calendar->periods as $index => $period) {
            if ($period->number !== $index + 1
                || !preg_match('/^(?:[01]\d|2[0-3]):[0-5]\d$/D', $period->start)
                || !preg_match('/^(?:[01]\d|2[0-3]):[0-5]\d$/D', $period->end)
                || $period->start >= $period->end || ($previousEnd !== null && $period->start < $previousEnd)
            ) {
                throw new UnprocessableEntityHttpException('Periods must be numbered in order with valid times that do not overlap.');
            }
            $previousEnd = $period->end;
        }
        $lunch = $calendar->lunch_after_period;
        if ($lunch !== null && ($lunch < 1 || $lunch >= $count)) {
            throw new UnprocessableEntityHttpException('Lunch must follow a teaching period before the final period.');
        }
        $staggeredLunch = $calendar->staggered_lunch_period ?? null;
        if ($staggeredLunch !== null && ($staggeredLunch < 1 || $staggeredLunch > $count
            || ($lunch !== null && $staggeredLunch <= $lunch))) {
            throw new UnprocessableEntityHttpException('The staggered lunch period must be after the lunch boundary and use an existing period.');
        }
        foreach ($calendar->blocked_slots as $slot) {
            if ($slot->period > $count || !in_array($slot->day, $days, true)) {
                throw new UnprocessableEntityHttpException('Each blocked slot must use a teaching day and period.');
            }
            $slot->label ??= '';
        }
        foreach ($config->soft->faculty_time_preference->ranges as $periods) {
            if (array_diff($periods, range(1, $count))) {
                throw new UnprocessableEntityHttpException('Faculty time preferences must use teaching periods.');
            }
        }
        if ($config->soft->student_min_free_periods->min_free > $count) {
            throw new UnprocessableEntityHttpException('The minimum free periods exceed the number of teaching periods.');
        }
        foreach ($config->soft->avoid_periods->rules as $rule) {
            if ($rule->period > $count || array_diff($rule->days ?? [], $days)) {
                throw new UnprocessableEntityHttpException('Each avoid-period rule must use a teaching day and period.');
            }
        }
    }

    private function validateJointGroups(array $groups): void
    {
        $codes = array_column($groups, 'group');
        if (count(array_unique($codes)) !== count($codes)) {
            throw new UnprocessableEntityHttpException('Each joint group can only be configured once.');
        }
        foreach ($groups as $group) {
            if (count(array_unique($group->members)) !== count($group->members)
                || array_intersect($group->members, $codes)
            ) {
                throw new UnprocessableEntityHttpException('Joint groups must have distinct members and cannot include a joint group.');
            }
        }
    }

    private function merge(\stdClass $defaults, \stdClass $data): \stdClass
    {
        foreach ($data as $key => $value) {
            $defaults->{$key} = $value instanceof \stdClass && ($defaults->{$key} ?? null) instanceof \stdClass
                ? $this->merge($defaults->{$key}, $value) : $value;
        }
        return $defaults;
    }

    private function current(\stdClass $contract): \stdClass
    {
        return is_file($this->path()) ? $this->read($this->path()) : $contract->defaults;
    }

    private function read(string $path): \stdClass
    {
        return json_decode(file_get_contents($path), flags: JSON_THROW_ON_ERROR);
    }

    private function contract(): \stdClass
    {
        return $this->read($this->projectRoot.'/front/config/timetable_settings.json');
    }

    private function path(): string
    {
        return $this->projectRoot.'/config/timetable.json';
    }
}
