<?php

namespace App\Controller;

use App\Timetable\TimetableService;
use App\Security\Account;
use App\Security\PortalVoter;
use App\Timetable\RunQueue;
use App\Timetable\SchedulingOverview;
use App\Timetable\SettingsStore;
use App\Timetable\TimetablePdf;
use App\Timetable\WeekLayout;
use EasyCorp\Bundle\EasyAdminBundle\Attribute\AdminRoute;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Security\Http\Attribute\IsGranted;

final class TimetableController extends AbstractController
{
    #[AdminRoute('/timetable', 'timetable', options: ['methods' => ['GET']])]
    #[IsGranted(PortalVoter::TIMETABLE)]
    public function timetable(Request $request, TimetableService $timetable): Response
    {
        return $this->publishedTimetable($request, $timetable, schoolView: false);
    }

    #[AdminRoute('/timetable/school', 'school_timetable', options: ['methods' => ['GET']])]
    #[IsGranted(PortalVoter::SCHOOL_TIMETABLE)]
    public function schoolTimetable(Request $request, TimetableService $timetable): Response
    {
        return $this->publishedTimetable($request, $timetable, schoolView: true);
    }

    private function publishedTimetable(Request $request, TimetableService $timetable, bool $schoolView): Response
    {
        $published = $timetable->read('/timetable/runs', ['published' => 'true']);
        $options = $schoolView ? ['scope' => 'school-faculty'] : [];
        $run = isset($published[0]) ? $timetable->read('/timetable/runs/'.$published[0]['id'], $options) : null;

        $schedule = $this->schedule($request, $run, $schoolView);

        return $this->render('portal/timetable.html.twig', [
            'run' => $run,
            'schedule' => $schedule,
            'move_options' => $this->moveOptions($timetable, $run, $schedule),
            'school_view' => $schoolView,
        ]);
    }

    #[AdminRoute('/timetable/generate', 'generate', options: ['methods' => ['GET']])]
    #[IsGranted(PortalVoter::GLOBAL_ADMIN)]
    public function generate(TimetableService $timetable, SchedulingOverview $overview, SettingsStore $settings): Response
    {
        $runs = $timetable->read('/timetable/runs');
        $running = array_find($runs, static fn (array $run): bool => $run['status'] === 'running');
        $config = $settings->payload();
        $summary = $overview->globalCounts();

        return $this->render('portal/generate.html.twig', [
            'runs' => array_slice($runs, 0, 5),
            'running' => $running,
            'assignments' => $summary['teaching_assignments'],
            'soai_sample_available' => $summary['soai_sample_available'] ?? false,
            'solver' => $config->config->solver,
            'hard_constraints' => $config->enabled_optional_hard_constraints,
        ]);
    }

    #[AdminRoute('/runs', 'runs', options: ['methods' => ['GET']])]
    #[IsGranted(PortalVoter::STAFF)]
    public function runs(Request $request, TimetableService $timetable): Response
    {
        $filters = ['' => 'All runs', 'running' => 'Running', 'succeeded' => 'Succeeded', 'failed' => 'Failed'];
        $filter = $request->query->getString('status');
        $filter = isset($filters[$filter]) ? $filter : '';
        $query = $filter === '' ? [] : ['status_filter' => $filter];

        return $this->render('portal/runs.html.twig', [
            'runs' => $timetable->read('/timetable/runs', $query),
            'filters' => $filters,
            'filter' => $filter,
        ]);
    }

    #[AdminRoute('/runs/bulk-delete', 'runs_bulk_delete', options: ['methods' => ['POST']])]
    #[IsGranted(PortalVoter::GLOBAL_ADMIN)]
    public function bulkDeleteRuns(Request $request, TimetableService $timetable): Response
    {
        $form = $request->request;
        if (!$this->isCsrfTokenValid('runs-bulk-delete', $form->getString('_token'))) {
            throw $this->createAccessDeniedException('The deletion form expired.');
        }
        try {
            if (!$form->getBoolean('confirm')) {
                throw new UnprocessableEntityHttpException('Select timetable runs and confirm deletion.');
            }
            $result = $timetable->deleteRuns(array_values($form->all('ids')));
            $deleted = $result['deleted'];
            if ($result['cleanup_pending']) {
                $this->addFlash('warning', 'Runs deleted, but some associated files could not be removed.');
            } else {
                $this->addFlash('success', $deleted === 1 ? 'Run and its files deleted.' : "$deleted runs and their files deleted.");
            }
        } catch (HttpExceptionInterface $error) {
            $this->addFlash('danger', $error->getMessage());
        }
        if ($form->getString('return') === 'generate') {
            return $this->redirectToRoute('admin_generate', status: Response::HTTP_SEE_OTHER);
        }
        $status = $form->getString('status');
        $parameters = in_array($status, ['failed', 'succeeded', 'running'], true) ? ['status' => $status] : [];

        return $this->redirectToRoute('admin_runs', $parameters, Response::HTTP_SEE_OTHER);
    }

    #[AdminRoute('/runs/{id}', 'run', options: ['methods' => ['GET'], 'requirements' => ['id' => '[a-zA-Z0-9_-]+']])]
    #[IsGranted(PortalVoter::STAFF)]
    public function run(string $id, Request $request, TimetableService $timetable): Response
    {
        $run = $timetable->read('/timetable/runs/'.$id);
        $panels = ['schedule' => 'Schedule', 'details' => 'Run details'];
        if ($run['status'] === 'succeeded' && $run['result']) {
            $panels += ['edit' => 'Move a session', 'exports' => 'Downloads'];
        }
        $panel = $request->query->getString('panel', $run['result'] ? 'schedule' : 'details');
        $panel = isset($panels[$panel]) ? $panel : 'details';

        $schedule = in_array($panel, ['schedule', 'edit'], true) ? $this->schedule($request, $run) : null;

        return $this->render('portal/run.html.twig', [
            'run' => $run,
            'schedule' => $schedule,
            'move_options' => $panel === 'schedule' ? $this->moveOptions($timetable, $run, $schedule) : null,
            'move_session' => $request->query->getString('session'),
            'move_filters' => $this->viewFilters($request->query->all()),
            'panels' => $panels,
            'panel' => $panel,
        ]);
    }

    #[AdminRoute('/runs/{id}/status', 'run_status', options: ['methods' => ['GET'], 'requirements' => ['id' => '[a-zA-Z0-9_-]+']])]
    #[IsGranted(PortalVoter::STAFF)]
    public function status(string $id, TimetableService $timetable): Response
    {
        $run = $timetable->read('/timetable/runs/'.$id);

        return $this->json(array_intersect_key($run, array_flip(['status', 'stage', 'elapsed_seconds', 'cancel_requested'])), headers: [
            'Cache-Control' => 'private, no-store',
        ]);
    }

    #[AdminRoute('/runs/{id}/move', 'move_session', options: [
        'methods' => ['POST'], 'requirements' => ['id' => '[a-zA-Z0-9_-]+'],
    ])]
    #[IsGranted(PortalVoter::STAFF)]
    public function moveSession(string $id, Request $request, TimetableService $timetable): Response
    {
        $form = $request->request;
        $json = $request->getPreferredFormat() === 'json';
        if (!$this->isCsrfTokenValid('move-'.$id, $form->getString('_token'))) {
            if ($json) {
                return $this->json(['detail' => 'The edit form expired. Reload the page and try again.'], 403);
            }
            throw $this->createAccessDeniedException('The edit form expired.');
        }

        $sessionId = $form->getString('session');
        $filters = $this->viewFilters($form->all());
        try {
            $run = $timetable->read('/timetable/runs/'.$id);
            $entries = array_column($run['result']['entries'] ?? [], null, 'session_id');
            if (!isset($entries[$sessionId])) {
                throw $this->createNotFoundException('Select a session from this run.');
            }
            $online = $form->getBoolean('online');
            $room = trim($form->getString('room'));
            if ($room === '' && !$online) {
                $room = $entries[$sessionId]['room'] ?? '';
                if ($room !== '') {
                    $rooms = $timetable->read('/rooms');
                    if (!in_array($room, array_column($rooms, 'code'), true)) {
                        $matches = array_values(array_filter($rooms, static fn (array $item): bool => $item['name'] === $room && $item['is_active']));
                        if (count($matches) === 1) {
                            $room = $matches[0]['code'];
                        }
                    }
                }
            }

            $edited = $timetable->editRun($id, [[
                'session_id' => $sessionId,
                'day' => $form->getString('day'),
                'start_period' => $form->getInt('period'),
                'room' => $online || $room === '' ? null : $room,
                'faculty_code' => trim($form->getString('faculty')) ?: null,
            ]]);
            $valid = $edited['status'] === 'succeeded';
            $this->addFlash(
                $valid ? 'success' : 'warning',
                $valid ? 'Session moved in a new timetable draft.' : 'The session move created a draft with validation issues.',
            );
            // A room or faculty move can take the session out of the original filter.
            $mode = $filters['by'] ?? 'group';
            if (in_array($mode, ['faculty', 'room'], true) && ($filters['entity'] ?? '') !== '') {
                $moved = array_column($edited['result']['entries'] ?? [], null, 'session_id')[$sessionId] ?? [];
                $filters['entity'] = $mode === 'room' ? ($moved['room'] ?? '') : ($moved['faculty_code'] ?? $moved['faculty'] ?? '');
            }
            $params = ['id' => $edited['id'], 'panel' => $valid ? 'schedule' : 'details'] + $filters;
            $url = $this->generateUrl('admin_run', $params);

            return $json ? $this->json(['location' => $url]) : $this->redirect($url, Response::HTTP_SEE_OTHER);
        } catch (HttpExceptionInterface $exception) {
            if ($json) {
                return $this->json(['detail' => $exception->getMessage()], $exception->getStatusCode());
            }
            $this->addFlash('danger', $exception->getMessage());

            return $this->redirectToRoute('admin_run', ['id' => $id, 'panel' => 'edit', 'session' => $sessionId] + $filters, Response::HTTP_SEE_OTHER);
        }
    }

    private function viewFilters(array $values): array
    {
        return array_filter(
            array_intersect_key($values, array_flip($this->isGranted(PortalVoter::GLOBAL_ADMIN)
                ? ['by', 'entity', 'layout', 'school']
                : ['by', 'entity', 'layout'])),
            static fn (mixed $value): bool => is_string($value) && $value !== '',
        );
    }

    private function moveOptions(TimetableService $timetable, ?array $run, array $schedule): ?array
    {
        if (!$this->isGranted(PortalVoter::STAFF) || ($run['status'] ?? '') !== 'succeeded'
            || !$schedule['entries'] || !$schedule['days'] || !$schedule['periods']) {
            return null;
        }

        $options = [];
        foreach (['rooms' => 'code', 'faculty' => 'employee_id'] as $resource => $code) {
            $options[$resource] = [];
            foreach ($timetable->read('/'.$resource) as $row) {
                if ($row['is_active']) {
                    $options[$resource][$row[$code]] = $row['name'];
                }
            }
            asort($options[$resource], SORT_NATURAL | SORT_FLAG_CASE);
        }

        return $options;
    }

    #[AdminRoute('/runs-action/{action}', 'run_action', options: [
        'methods' => ['POST'], 'requirements' => ['action' => 'start|cancel|publish|unpublish|delete'],
    ])]
    #[IsGranted(PortalVoter::GLOBAL_ADMIN)]
    public function changeRun(
        string $action,
        Request $request,
        TimetableService $timetable,
        RunQueue $queue,
        SettingsStore $settings,
        SchedulingOverview $overview,
    ): Response {
        $id = $request->request->getString('id');
        if (!$this->isCsrfTokenValid('run-'.$action.'-'.$id, $request->request->getString('_token'))) {
            throw $this->createAccessDeniedException('The run form expired.');
        }
        if ($action !== 'start' && !preg_match('/^[a-zA-Z0-9_-]+$/D', $id)) {
            throw $this->createNotFoundException();
        }
        try {
            if ($action === 'start') {
                $seconds = $request->request->getString('seconds');
                $profile = $request->request->getString('profile', 'saved');
                if (!in_array($profile, ['saved', 'soai-sample'], true)) {
                    throw new UnprocessableEntityHttpException('Unknown timetable profile.');
                }
                if ($profile === 'soai-sample' && !($overview->globalCounts()['soai_sample_available'] ?? false)) {
                    throw new UnprocessableEntityHttpException('Import the SoAI-only sample to use this profile.');
                }
                $config = json_decode(json_encode($settings->payload($profile)->config, JSON_THROW_ON_ERROR), true, flags: JSON_THROW_ON_ERROR);
                if ($seconds !== '') {
                    $config['solver']['max_time_seconds'] = $seconds;
                }
                $runId = $queue->enqueue($config);
                $this->addFlash('success', 'Timetable generation started.');

                return $this->redirectToRoute('admin_run', ['id' => $runId]);
            }
            if ($action === 'delete') {
                if (!$request->request->getBoolean('confirm')) {
                    $this->addFlash('warning', 'Confirm that you want to delete this run.');

                    return $this->redirectToRoute('admin_run', ['id' => $id, 'panel' => 'details']);
                }
                $removed = $timetable->deleteRuns([$id]);
                $this->addFlash($removed['cleanup_pending'] ? 'warning' : 'success',
                    $removed['cleanup_pending'] ? 'Run deleted. Some files are pending cleanup.' : 'Run deleted.');

                return $this->redirectToRoute('admin_runs');
            }
            $handled = match ($action) {
                'cancel' => $queue->cancelIfOwned($id),
                'publish', 'unpublish' => $queue->publishIfOwned($id, $action === 'publish'),
                default => false,
            };
            if (!$handled) {
                throw $this->createNotFoundException('Run not found.');
            }
            match ($action) {
                'cancel' => $this->addFlash('warning', 'Cancellation requested.'),
                'publish' => $this->addFlash('success', 'Timetable published.'),
                'unpublish' => $this->addFlash('success', 'Timetable unpublished.'),
            };
        } catch (HttpExceptionInterface $exception) {
            $this->addFlash('danger', $exception->getMessage());
        }

        return $action === 'start' ? $this->redirectToRoute('admin_generate') : $this->redirectToRoute('admin_run', ['id' => $id]);
    }

    #[AdminRoute('/downloads/{id}/{file}', 'download', options: [
        'methods' => ['GET'],
        'requirements' => ['id' => '[a-zA-Z0-9_-]+', 'file' => '[a-zA-Z0-9_.-]+'],
    ])]
    #[IsGranted(PortalVoter::TIMETABLE)]
    public function download(string $id, string $file, Request $request, TimetableService $timetable, TimetablePdf $pdf): Response
    {
        if ($file === 'timetable.pdf') {
            /** @var Account $account */
            $account = $this->getUser();
            $by = $account->role === 'FACULTY' ? 'faculty' : 'group';
            $schoolView = $request->query->getString('scope') === 'school-faculty';
            if ($schoolView) {
                $this->denyAccessUnlessGranted(PortalVoter::SCHOOL_TIMETABLE);
            }
            if ($this->isGranted(PortalVoter::STAFF)) {
                $by = $request->query->getString('by', 'group');
            }

            $query = ['by' => $by];
            if ($schoolView) {
                $query['scope'] = 'school-faculty';
            }
            $entity = $request->query->getString('entity');
            if (($schoolView || $this->isGranted(PortalVoter::STAFF)) && $entity !== '') {
                $query['entity'] = $entity;
            }
            if ($this->isGranted(PortalVoter::GLOBAL_ADMIN) && ($school = $request->query->getString('school')) !== '') {
                $query['school'] = $school;
            }

            return $pdf->download($id, $query) ?? throw $this->createNotFoundException('Timetable PDF unavailable.');
        }
        if (!str_ends_with($file, '.xlsx') && !str_ends_with($file, '.csv') && !str_ends_with($file, '.json')) {
            throw $this->createNotFoundException();
        }

        return $timetable->download($id, $file);
    }

    private function schedule(Request $request, ?array $run, bool $schoolView = false): array
    {
        $result = $run['result'] ?? [];
        $staff = $this->isGranted(PortalVoter::STAFF);
        $mode = $schoolView ? 'faculty' : ($staff ? $request->query->getString('by', 'group') : 'group');
        $mode = in_array($mode, ['group', 'faculty', 'room'], true) ? $mode : 'group';
        $entity = $staff || $schoolView ? $request->query->getString('entity') : '';
        $calendar = $result['calendar'] ?? [];
        $parents = $result['group_parents'] ?? [];
        $allEntries = $result['entries'] ?? [];
        $schools = $this->isGranted(PortalVoter::GLOBAL_ADMIN)
            ? array_values(array_unique(array_filter(array_column($allEntries, 'school'))))
            : [];
        natcasesort($schools);
        $school = $request->query->getString('school');
        $school = in_array($school, $schools, true) ? $school : '';
        $relatedGroups = $entity === '' || $mode !== 'group' ? [] : WeekLayout::relatedGroups($entity, $parents);
        $options = [];
        $entriesByDay = [];
        foreach ($allEntries as $entry) {
            if ($school !== '' && ($entry['school'] ?? '') !== $school) {
                continue;
            }
            $values = match ($mode) {
                'faculty' => [($entry['faculty_code'] ?: $entry['faculty']) => $entry['faculty']],
                'room' => isset($entry['room']) ? [$entry['room'] => $entry['room']] : [],
                'group' => [$entry['group_code'] => $entry['group_name']],
            };
            $groupCodes = $entry['attending_group_codes'] ?? [];
            if ($mode === 'group') {
                foreach ($groupCodes as $code) {
                    $values[$code] ??= $code;
                }
            }
            foreach ($values as $value => $label) {
                if (!isset($options[$value]) || $options[$value] === (string) $value) {
                    $options[$value] = $label;
                }
            }
            if ($entity === '' || isset($values[$entity]) || array_intersect_key($values, $relatedGroups)) {
                $entry['hue'] = crc32($entry['subject']) % 360;
                $entriesByDay[$entry['day']][] = $entry;
            }
        }
        if ($mode === 'group') {
            if ($school === '') {
                foreach ($parents as $code => $parent) {
                    $options[$code] ??= $code;
                }
            } else {
                foreach (array_keys($options) as $code) {
                    foreach (WeekLayout::ancestors((string) $code, $parents) as $group => $_) {
                        $options[$group] ??= $group;
                    }
                }
            }
        }
        asort($options, SORT_NATURAL | SORT_FLAG_CASE);
        foreach ($entriesByDay as $day => $entries) {
            usort($entries, static fn (array $a, array $b) => [$a['start_period'], -$a['end_period']] <=> [$b['start_period'], -$b['end_period']]);
            $entriesByDay[$day] = $entries;
        }
        $blocks = [];
        foreach ($calendar['blocked_slots'] ?? [] as $block) {
            $blocks[$block['day']][$block['period']][] = $block['label'] ?: 'Blocked';
        }
        if ($mode === 'group' && $relatedGroups) {
            foreach ($calendar['group_blocked_slots'] ?? [] as $block) {
                if (isset($relatedGroups[$block['group_code']])) {
                    $blocks[$block['day']][$block['period']][] = $block['label'] ?: 'Blocked';
                }
            }
        }

        $periods = array_column($calendar['periods'] ?? [], null, 'number');
        $layout = $request->query->getString('layout') === 'agenda' ? 'agenda' : 'week';

        return [
            'days' => $calendar['days'] ?? array_keys($entriesByDay),
            'periods' => $periods,
            'staggered_lunch_period' => $calendar['staggered_lunch_period'] ?? null,
            'layout' => $layout,
            'grid' => $layout === 'week' ? $this->weekGrid($periods, $calendar['lunch_after_period'] ?? null, $entriesByDay, $blocks) : null,
            'entries' => $entriesByDay,
            'mode' => $mode,
            'entity' => $entity,
            'options' => $options,
            'school' => $school,
            'schools' => $schools,
        ];
    }

    private function weekGrid(array $periods, ?int $lunchAfter, array $entriesByDay, array $blocks): array
    {
        $columns = [];
        $periodColumns = [];
        foreach ($periods as $number => $period) {
            $periodColumns[$number] = count($columns) + 1;
            $columns[] = $period;
            if ($number === $lunchAfter) {
                $columns[] = null;
            }
        }

        $days = [];
        foreach ($entriesByDay as $day => $entries) {
            $started = array_filter($entries, static fn (array $entry) => isset($periodColumns[$entry['start_period']]));
            foreach (WeekLayout::placements($started) as [$lane, $entry]) {
                $start = $periodColumns[$entry['start_period']];
                $end = $periodColumns[$entry['end_period']] ?? $start;
                $days[$day][] = [
                    'entry' => $entry,
                    'start' => $start,
                    'end' => $end + 1,
                    'lane' => $lane + 1,
                ];
            }
        }

        return ['columns' => $columns, 'days' => $days, 'blocks' => $blocks];
    }
}
