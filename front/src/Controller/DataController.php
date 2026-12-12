<?php

namespace App\Controller;

use App\Api\TimetableApi;
use App\Security\PortalVoter;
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
    public function imports(Request $request, TimetableApi $api): Response
    {
        $tab = $request->query->getString('tab', 'workbook');
        if (!in_array($tab, ['workbook', 'seeder'], true)) {
            throw $this->createNotFoundException('Unknown import tab.');
        }
        $fields = $tab === 'seeder' ? $api->json('GET', '/data/seed')['properties'] : [];
        $values = array_map(static fn (array $field) => $field['default'], $fields);
        $sessionKey = 'imports_report_'.$tab;
        $result = null;
        $error = null;
        $errorKind = 'error';
        if ($request->isMethod('POST')) {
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
                    $result = $api->json('POST', '/data/seed', ['json' => $payload]);
                } else {
                    $file = $request->files->get('workbook');
                    if (!$request->request->getBoolean('confirm')) {
                        $error = 'Confirm that the workbook should replace the current scheduling data.';
                        $errorKind = 'warning';
                    } elseif (!$file instanceof UploadedFile || !$file->isValid() || $file->getSize() > 20 * 1024 * 1024) {
                        $error = 'Choose an Excel workbook up to 20 MB.';
                    } else {
                        $result = $api->json('POST', '/data/import', [
                            'body' => $file->getContent(),
                            'headers' => ['Content-Type' => 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'],
                        ]);
                    }
                }
                if ($result['ok'] ?? false) {
                    $request->getSession()->set($sessionKey, $result['counts']);
                    $this->addFlash('success', $tab === 'seeder' ? 'Sample dataset added.' : 'Workbook imported.');

                    return $this->redirectToRoute('admin_imports', ['tab' => $tab], Response::HTTP_SEE_OTHER);
                }
            } catch (HttpExceptionInterface $exception) {
                $error = $exception->getMessage();
            }
        }

        return $this->render('portal/imports.html.twig', [
            'tab' => $tab, 'result' => $result, 'error' => $error, 'error_kind' => $errorKind,
            'summary' => $api->json('GET', '/data/summary'),
            'report' => $request->isMethod('GET') ? $request->getSession()->remove($sessionKey) : null,
            'seed_fields' => $fields, 'seed_values' => $values,
        ]);
    }

    #[AdminRoute('/imports/{file}', 'import_file', options: [
        'methods' => ['GET'], 'requirements' => ['file' => 'template|sample|export'],
    ])]
    #[AdminRoute('/workbooks/{file}', 'workbook', options: [
        'methods' => ['GET'], 'requirements' => ['file' => 'template|sample|export'],
    ])]
    #[IsGranted(PortalVoter::GLOBAL_ADMIN)]
    public function workbook(string $file, Request $request, TimetableApi $api): Response
    {
        $query = $file === 'template' && $request->query->getBoolean('blank') ? ['blank' => 'true'] : [];

        return $api->download('/data/'.$file, $query);
    }
}
