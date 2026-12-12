<?php

namespace App\Controller;

use App\Api\TimetableApi;
use App\Form\TimetableSettings;
use App\Security\PortalVoter;
use EasyCorp\Bundle\EasyAdminBundle\Attribute\AdminRoute;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Security\Http\Attribute\IsGranted;

#[IsGranted(PortalVoter::STAFF)]
final class TimetableSettingsController extends AbstractController
{
    private const SECTIONS = [
        'calendar' => 'Calendar',
        'solver' => 'Solver',
        'hard' => 'Hard constraints',
        'constraints' => 'Flexible constraints',
        'soft' => 'Soft constraints',
        'joint_groups' => 'Joint groups',
    ];

    #[AdminRoute('/timetable/availability', 'room_availability', options: ['methods' => ['GET']])]
    public function rooms(Request $request, TimetableApi $api): Response
    {
        $runs = $api->json('GET', '/timetable/runs', ['query' => ['status_filter' => 'succeeded']]);
        $id = $request->query->getString('run');
        if ($runs === []) {
            return $this->render('portal/room_availability.html.twig', ['runs' => []]);
        }
        if ($id === '') {
            $published = array_find($runs, static fn (array $run): bool => $run['published']);
            $id = ($published ?? $runs[0])['id'];
        }
        if (!preg_match('/^[a-zA-Z0-9_-]+$/D', $id)) {
            throw $this->createNotFoundException();
        }

        $run = $api->json('GET', '/timetable/runs/'.$id);
        if ($run['status'] !== 'succeeded' || !$run['result']) {
            throw $this->createNotFoundException('Choose a succeeded run with a timetable.');
        }
        if (!in_array($id, array_column($runs, 'id'), true)) {
            $runs[] = $run;
        }
        $calendar = $run['result']['calendar'] ?? [];
        $days = $calendar['days'] ?? [];
        $periods = array_column($calendar['periods'] ?? [], null, 'number');
        $day = $request->query->getString('day');
        $day = in_array($day, $days, true) ? $day : '';
        $period = $request->query->getInt('period');
        $period = isset($periods[$period]) ? $period : 0;
        $query = trim($request->query->getString('q'));
        $rooms = $api->json('GET', '/rooms/availability', ['query' => ['run_id' => $id]])['rooms'];

        $matching = [];
        foreach ($rooms as $room) {
            if ($query !== '' && mb_stripos($room['code'].' '.$room['name'], $query) === false) {
                continue;
            }
            $room['occupied'] = array_filter($room['occupied'], static fn (array $slot): bool =>
                ($day === '' || $slot['day'] === $day)
                && ($period === 0 || ($slot['start_period'] <= $period && $slot['end_period'] >= $period))
            );
            usort($room['occupied'], static fn (array $left, array $right): int =>
                [array_search($left['day'], $days, true), $left['start_period']]
                <=> [array_search($right['day'], $days, true), $right['start_period']]
            );
            $matching[] = $room;
        }

        return $this->render('portal/room_availability.html.twig', [
            'runs' => $runs, 'run' => $run, 'days' => $days, 'periods' => $periods,
            'day' => $day, 'period' => $period, 'q' => $query, 'rooms' => $matching,
        ]);
    }

    #[AdminRoute('/timetable/constraints', 'constraints', options: ['methods' => ['GET', 'POST']])]
    public function constraints(Request $request, TimetableApi $api): Response
    {
        if ($request->isMethod('POST')) {
            $this->denyAccessUnlessGranted(PortalVoter::GLOBAL_ADMIN);
            if (!$this->isCsrfTokenValid('timetable-constraints', $request->request->getString('_token'))) {
                throw $this->createAccessDeniedException('The constraints form expired.');
            }
        }

        $current = $api->jsonObject('GET', '/timetable/config');
        $sections = self::SECTIONS;
        $section = $request->query->getString('section', 'calendar');
        $section = isset($sections[$section]) ? $section : array_key_first($sections);
        $version = hash('sha256', json_encode($current->config, JSON_THROW_ON_ERROR));
        $structured = in_array($section, ['calendar', 'joint_groups'], true);
        $saved = $current->config->{$section};
        $shown = $structured ? $saved : json_encode($saved, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
        $error = null;
        $outdated = false;

        if ($request->isMethod('POST')) {
            $form = $request->request;
            $confirmReset = $form->getString('action') === 'reset';
            try {
                if (!$confirmReset) {
                    if ($structured && !$form->getBoolean('editor_complete')) {
                        throw new \InvalidArgumentException('The settings form was incomplete. Reload and try again.');
                    }
                    $shown = match ($section) {
                        'calendar' => TimetableSettings::readCalendar($form),
                        'joint_groups' => TimetableSettings::readJointGroups($form),
                        default => $form->getString('settings'),
                    };
                }
                if (!hash_equals($version, $form->getString('version'))) {
                    $outdated = true;
                    throw new \InvalidArgumentException('The settings changed while this page was open. Reload before saving.');
                }

                if ($confirmReset) {
                    if (!$form->getBoolean('confirm')) {
                        throw new \InvalidArgumentException('Confirm that you want to restore the defaults.');
                    }
                    $api->json('POST', '/timetable/config/reset');
                } else {
                    $current->config->{$section} = $structured ? $shown : json_decode($shown, flags: JSON_THROW_ON_ERROR);
                    $api->json('PUT', '/timetable/config', ['json' => $current->config]);
                }
                $this->addFlash('success', $confirmReset ? 'Default constraints restored.' : 'Timetable settings saved.');

                return $this->redirectToRoute('admin_constraints', ['section' => $section]);
            } catch (HttpExceptionInterface|\InvalidArgumentException $exception) {
                $error = $exception->getMessage();
            } catch (\JsonException $exception) {
                $error = 'Invalid JSON. '.$exception->getMessage();
            }
        }

        return $this->render('portal/constraints.html.twig', [
            'sections' => $sections, 'section' => $section, 'settings' => $shown,
            'version' => $version, 'error' => $error, 'outdated' => $outdated,
            'structured' => $structured,
            'calendar_days' => $section === 'calendar' ? array_values(array_unique([...((array) $shown)['days'], ...TimetableSettings::DAYS])) : [],
            'group_choices' => $section === 'joint_groups' && $this->isGranted(PortalVoter::GLOBAL_ADMIN)
                ? $api->json('GET', '/groups') : [],
            'summary' => $current->summary,
        ]);
    }
}
