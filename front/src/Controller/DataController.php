<?php

namespace App\Controller;

use App\Security\KeycloakSchoolProvisioning;
use App\Security\PortalVoter;
use App\Timetable\SchedulingOverview;
use App\Timetable\StudentRoster;
use App\Timetable\TimetableService;
use App\Timetable\WorkbookData;
use App\Timetable\WorkbookSeeder;
use EasyCorp\Bundle\EasyAdminBundle\Attribute\AdminRoute;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\File\UploadedFile;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Security\Http\Attribute\IsGranted;

final class DataController extends AbstractController
{
    #[AdminRoute('/imports', 'imports', options: ['methods' => ['GET', 'POST']])]
    #[AdminRoute('/workbooks', 'workbooks', options: ['methods' => ['GET', 'POST']])]
    #[IsGranted(PortalVoter::GLOBAL_ADMIN)]
    public function imports(Request $request, WorkbookData $workbook, WorkbookSeeder $seeder, SchedulingOverview $overview, StudentRoster $roster, TimetableService $timetable, KeycloakSchoolProvisioning $keycloak): Response
    {
        $tab = $request->query->getString('tab', 'workbook');
        if (!in_array($tab, ['workbook', 'seeder', 'roster'], true)) {
            throw $this->createNotFoundException('Unknown import tab.');
        }
        $fields = $tab === 'seeder' ? $seeder->fields() : [];
        $values = array_map(static fn (array $field) => $field['default'], $fields);
        $sessionKey = 'imports_report_'.$tab;
        $result = null;
        $error = null;
        $errorKind = 'error';
        if ($request->isMethod('POST')) {
            $administratorPassword = $tab === 'seeder' ? $request->request->getString('administrator_password') : '';
            $request->request->remove('administrator_password');
            if (!$this->isCsrfTokenValid($tab, $request->request->getString('_token'))) {
                throw $this->createAccessDeniedException('The import form expired.');
            }
            try {
                if ($tab === 'seeder') {
                    $payload = [];
                    foreach ($fields as $name => $schema) {
                        $value = $request->request->getString($name, (string) $values[$name]);
                        $values[$name] = $value;
                        $number = $schema['type'] === 'integer' ? filter_var($value, FILTER_VALIDATE_INT) : false;
                        $payload[$name] = $number === false ? $value : $number;
                    }
                    $result = $seeder->seed($payload,
                        static fn (array $codes): \Closure => $keycloak->synchronize($codes, $administratorPassword));
                } elseif ($tab === 'roster') {
                    $file = $request->files->get('workbook');
                    if (!$file instanceof UploadedFile || !$file->isValid() || $file->getSize() > 20 * 1024 * 1024) {
                        $error = 'Choose an Excel workbook up to 20 MB.';
                    } else {
                        $form = $request->request;
                        $groupId = $form->getInt('group_id') ?: null;
                        $result = $roster->import($file->getPathname(), $form->getString('email_domain'), $groupId, [
                            'course_id' => $form->getInt('course_id') ?: null,
                            'parent_group_id' => $form->getInt('parent_group_id') ?: null,
                            'capacity' => $form->getInt('capacity') ?: null,
                            'group_type' => $form->getString('group_type'),
                            'code' => trim($form->getString('code')),
                            'name' => trim($form->getString('name')),
                        ], $form->getBoolean('replace'));
                    }
                } else {
                    $file = $request->files->get('workbook');
                    if (!$request->request->getBoolean('confirm')) {
                        $error = 'Confirm that the workbook should replace the current scheduling data.';
                        $errorKind = 'warning';
                    } elseif (!$file instanceof UploadedFile || !$file->isValid() || $file->getSize() > 20 * 1024 * 1024) {
                        $error = 'Choose an Excel workbook up to 20 MB.';
                    } else {
                        $result = $workbook->import($file->getPathname());
                    }
                }
                if ($result['ok'] ?? false) {
                    $request->getSession()->set($sessionKey, $result['counts']);
                    $this->addFlash('success', match ($tab) { 'seeder' => 'Sample dataset and Keycloak school permissions added.', 'roster' => 'Student roster imported.', default => 'Workbook imported.' });

                    return $this->redirectToRoute('admin_imports', ['tab' => $tab], Response::HTTP_SEE_OTHER);
                }
            } catch (HttpExceptionInterface $exception) {
                $error = $exception->getMessage();
            }
        }

        return $this->render('portal/imports.html.twig', [
            'tab' => $tab, 'result' => $result, 'error' => $error, 'error_kind' => $errorKind,
            'summary' => $overview->globalCounts(),
            'report' => $request->isMethod('GET') ? $request->getSession()->remove($sessionKey) : null,
            'roster_groups' => $tab === 'roster' ? $timetable->read('/groups') : [],
            'roster_courses' => $tab === 'roster' ? $timetable->read('/courses') : [],
            'roster_values' => $tab === 'roster' ? $request->request->all() : [],
            'seed_fields' => $fields, 'seed_values' => $values,
        ]);
    }

    #[AdminRoute('/imports/roster-template.xlsx', 'student_roster_template', options: ['methods' => ['GET']])]
    #[IsGranted(PortalVoter::GLOBAL_ADMIN)]
    public function rosterTemplate(StudentRoster $roster): Response
    {
        return $roster->template();
    }

    #[AdminRoute('/imports/{file}', 'import_file', options: [
        'methods' => ['GET'], 'requirements' => ['file' => 'template|sample|sample-soai|sample-soai-config|export'],
    ])]
    #[AdminRoute('/workbooks/{file}', 'workbook', options: [
        'methods' => ['GET'], 'requirements' => ['file' => 'template|sample|export'],
    ])]
    #[IsGranted(PortalVoter::GLOBAL_ADMIN)]
    public function workbook(string $file, Request $request, WorkbookData $workbook): Response
    {
        $sample = match ($file) {
            'sample' => ['sample_data.xlsx', 'timetable_data_sample.xlsx'],
            'template' => $request->query->getBoolean('blank') ? null : ['sample_data.xlsx', 'timetable_data_template.xlsx'],
            'sample-soai' => ['bennett-sem2-2026-27/soai_sem2_sample.xlsx', 'soai_sem2_sample.xlsx'],
            'sample-soai-config' => [
                'bennett-sem2-2026-27/pdf-hybrid-trial/pdf-timetable-config.toml',
                'soai_sem2_config.toml',
            ],
            default => null,
        };
        if ($sample !== null) {
            [$relativePath, $name] = $sample;
            $path = $this->getParameter('kernel.project_dir').'/../samples/'.$relativePath;
            if (!is_file($path)) {
                throw $this->createNotFoundException('The sample download is unavailable.');
            }
            $response = $this->file($path, $name);
            $response->headers->set('Content-Type', $file === 'sample-soai-config'
                ? 'application/toml' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
            $response->headers->set('Cache-Control', 'private, no-store');

            return $response;
        }
        return $workbook->download($file);
    }
}
