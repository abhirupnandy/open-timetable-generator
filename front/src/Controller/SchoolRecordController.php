<?php

namespace App\Controller;

use App\Timetable\TimetableService;
use App\Form\SchoolRecordForm;
use App\Security\Account;
use App\Security\PortalVoter;
use App\Timetable\RecordCleanup;
use EasyCorp\Bundle\EasyAdminBundle\Attribute\AdminRoute;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Security\Http\Attribute\IsGranted;

#[IsGranted(PortalVoter::STAFF)]
final class SchoolRecordController extends AbstractController
{
    #[AdminRoute('/records-cleanup', 'record_cleanup', options: ['methods' => ['GET', 'POST']])]
    #[IsGranted(PortalVoter::GLOBAL_ADMIN)]
    public function cleanup(Request $request, TimetableService $timetable, RecordCleanup $cleanup): Response
    {
        $error = null;
        $report = null;
        $mode = '';
        $ids = [];
        if ($request->isMethod('POST')) {
            if (!$this->isCsrfTokenValid('school-record-cleanup', $request->request->getString('_token'))) {
                throw $this->createAccessDeniedException('The cleanup form expired.');
            }
            $mode = $request->request->getString('mode');
            $ids = array_map(
                static fn (mixed $value) => filter_var($value, FILTER_VALIDATE_INT, ['options' => ['min_range' => 1]]),
                $request->request->all('ids'),
            );
            try {
                $selection = [
                    'mode' => $mode, 'ids' => array_values($ids), 'confirm' => $request->request->getBoolean('confirm'),
                ];
                $report = $cleanup->clear($selection);
                $request->getSession()->set('school_records_cleanup_report', $report);
                $this->addFlash('success', 'Scheduling data cleared.');

                return $this->redirectToRoute('admin_record_cleanup', status: Response::HTTP_SEE_OTHER);
            } catch (HttpExceptionInterface $exception) {
                $error = $exception->getMessage();
            }
        } else {
            $report = $request->getSession()->remove('school_records_cleanup_report');
        }

        return $this->render('portal/record_cleanup.html.twig', [
            'schools' => $timetable->read('/schools'),
            'batches' => array_values(array_filter(
                $timetable->read('/groups'),
                static fn (array $row): bool => $row['group_type'] === 'BATCH',
            )),
            'error' => $error, 'report' => $report, 'mode' => $mode, 'ids' => $ids,
        ]);
    }

    #[AdminRoute('/records/{resource}', 'records', options: ['methods' => ['GET']])]
    public function records(string $resource, Request $request, TimetableService $timetable): Response
    {
        [$label, $columns, $singular] = SchoolRecordForm::TABLES[$resource] ?? throw $this->createNotFoundException();
        $rows = $timetable->read('/'.$resource);
        $query = trim($request->query->getString('q'));
        if ($query !== '') {
            $rows = array_values(array_filter($rows, static function (array $row) use ($columns, $query): bool {
                foreach ($columns as $column) {
                    if (mb_stripos((string) ($row[$column] ?? ''), $query) !== false) {
                        return true;
                    }
                }

                return false;
            }));
        }
        $sort = $request->query->getString('sort');
        $sort = in_array($sort, $columns, true) ? $sort : '';
        $direction = $request->query->getString('direction') === 'desc' ? 'desc' : 'asc';
        if ($sort !== '') {
            usort($rows, static function (array $left, array $right) use ($sort, $direction): int {
                $a = $left[$sort] ?? null;
                $b = $right[$sort] ?? null;
                if ($a === null || $b === null) {
                    return ($a === null) <=> ($b === null);
                }
                $comparison = is_int($a) && is_int($b) ? $a <=> $b : strnatcasecmp((string) $a, (string) $b);

                return $direction === 'desc' ? -$comparison : $comparison;
            });
        }
        $pages = max(1, (int) ceil(count($rows) / 30));
        $page = max(1, min($pages, $request->query->getInt('page', 1)));

        return $this->render('portal/records.html.twig', [
            'resources' => SchoolRecordForm::TABLES, 'resource' => $resource, 'label' => $label,
            'columns' => $columns, 'singular' => $singular,
            'rows' => array_slice($rows, ($page - 1) * 30, 30), 'q' => $query, 'page' => $page, 'pages' => $pages,
            'sort' => $sort, 'direction' => $direction,
            'can_create' => $this->isGranted(PortalVoter::RECORD_WRITE, ['resource' => $resource]),
            'bulk_selection' => $request->getSession()->remove('record-bulk-selection-'.$resource) ?? [],
        ]);
    }

    #[AdminRoute('/records/{resource}/bulk-delete', 'record_bulk_delete', options: ['methods' => ['POST']])]
    public function bulkDelete(string $resource, Request $request, TimetableService $timetable): Response
    {
        if (!isset(SchoolRecordForm::TABLES[$resource])) {
            throw $this->createNotFoundException();
        }
        if ($resource === 'rooms') {
            $this->denyAccessUnlessGranted(PortalVoter::ROOM_DELETE);
        } else {
            $this->denyAccessUnlessGranted(PortalVoter::RECORD_WRITE, ['resource' => $resource]);
        }
        if (!$this->isCsrfTokenValid('bulk-delete-'.$resource, $request->request->getString('_token'))) {
            throw $this->createAccessDeniedException('The deletion form expired.');
        }
        $ids = array_values(array_unique(array_map(
            static fn (mixed $value) => filter_var($value, FILTER_VALIDATE_INT, ['options' => ['min_range' => 1]]),
            $request->request->all('ids'),
        )));
        if (!$ids || in_array(false, $ids, true) || !$request->request->getBoolean('confirm')) {
            $this->addFlash('warning', 'Select records and confirm deletion.');
        } else {
            try {
                $timetable->deleteRecords($resource, $ids);
                $this->addFlash('success', count($ids) === 1 ? '1 selected record deleted.' : count($ids).' selected records deleted.');
            } catch (HttpExceptionInterface $exception) {
                $this->addFlash('error', $exception->getMessage());
                $request->getSession()->set('record-bulk-selection-'.$resource, $ids);
            }
        }

        return $this->redirectToRoute('admin_records', $this->listParameters($resource, $request), Response::HTTP_SEE_OTHER);
    }

    #[AdminRoute('/records/rooms/{id}/delete', 'room_delete', options: [
        'methods' => ['POST'], 'requirements' => ['id' => '[0-9]+'],
    ])]
    #[IsGranted(PortalVoter::ROOM_DELETE)]
    public function deleteRoom(int $id, Request $request, TimetableService $timetable): Response
    {
        if (!$this->isCsrfTokenValid('delete-room-'.$id, $request->request->getString('_token'))) {
            throw $this->createAccessDeniedException('The deletion form expired.');
        }
        $room = $timetable->read('/rooms/'.$id);
        $this->denyAccessUnlessGranted(PortalVoter::ROOM_DELETE, $room);

        if (!$request->request->getBoolean('confirm')) {
            $this->addFlash('warning', 'Confirm that you want to delete this room.');
        } else {
            try {
                $timetable->deleteRecords('rooms', [$id]);
                $this->addFlash('success', sprintf('Room %s deleted.', $room['code']));
            } catch (HttpExceptionInterface $exception) {
                $this->addFlash('error', $exception->getMessage());
            }
        }

        return $this->redirectToRoute('admin_records', $this->listParameters('rooms', $request), Response::HTTP_SEE_OTHER);
    }

    #[AdminRoute('/records/{resource}/new', 'record_new', options: ['methods' => ['GET', 'POST']])]
    #[AdminRoute('/records/{resource}/{id}/edit', 'record_edit', options: [
        'methods' => ['GET', 'POST'], 'requirements' => ['id' => '[0-9]+'],
    ])]
    public function edit(string $resource, Request $request, TimetableService $timetable, SchoolRecordForm $form, ?int $id = null): Response
    {
        [, , $singular] = SchoolRecordForm::TABLES[$resource] ?? throw $this->createNotFoundException();
        $this->denyAccessUnlessGranted(PortalVoter::RECORD_WRITE, ['resource' => $resource]);
        $apiPath = '/'.$resource.($id === null ? '' : '/'.$id);
        $row = $id === null ? null : $timetable->read($apiPath);
        $this->denyAccessUnlessGranted(PortalVoter::RECORD_WRITE, ['resource' => $resource, 'row' => $row]);

        /** @var Account $account */
        $account = $this->getUser();
        $fields = $form->fields($resource);
        $values = $row ?? array_map(static fn (array $field) => $field['default'] ?? null, $fields);
        if ($account->schoolId !== null && isset($fields['school_id'])) {
            $values['school_id'] = $account->schoolId;
        }

        $return = $this->listParameters($resource, $request);
        $route = $id === null ? 'admin_record_new' : 'admin_record_edit';
        $modal = $request->query->getBoolean('modal');
        $action = $this->generateUrl($route, $return + ['id' => $id, 'modal' => $modal ? 1 : null]);
        $csrfKey = 'school-record-'.$resource.'-'.($id ?? 'new');
        $errors = [];
        $error = null;
        if ($request->isMethod('POST')) {
            if (!$this->isCsrfTokenValid($csrfKey, $request->request->getString('_token'))) {
                throw $this->createAccessDeniedException('The edit form expired.');
            }
            [$values, $payload, $errors] = $form->submitted($fields, $request->request, $account->schoolId);
            if (!$errors) {
                try {
                    $timetable->saveRecord($resource, $id, $payload);
                    $this->addFlash('success', ucfirst($singular).($id === null ? ' created.' : ' updated.'));
                    $location = $this->generateUrl('admin_records', $return);

                    return $modal ? $this->json(['location' => $location]) : $this->redirect($location, Response::HTTP_SEE_OTHER);
                } catch (HttpExceptionInterface $exception) {
                    $error = $exception->getMessage();
                }
            }
        }

        return $this->render($modal ? 'portal/record_form.html.twig' : 'portal/record_edit.html.twig', [
            'resource' => $resource, 'id' => $id, 'singular' => $singular,
            'fields' => $fields, 'values' => $values, 'references' => $form->references($fields),
            'action' => $action, 'return' => $return, 'csrf_key' => $csrfKey,
            'errors' => $errors, 'error' => $error,
        ], new Response(status: $errors || $error ? Response::HTTP_UNPROCESSABLE_ENTITY : Response::HTTP_OK));
    }

    private function listParameters(string $resource, Request $request): array
    {
        return ['resource' => $resource] + array_filter(
            array_intersect_key($request->query->all(), array_flip(['q', 'sort', 'direction', 'page'])),
            static fn (mixed $value): bool => is_string($value) && $value !== '',
        );
    }
}
