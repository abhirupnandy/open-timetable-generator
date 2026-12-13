<?php

namespace App\Controller;

use App\Timetable\TimetableService;
use App\Security\AccountType;
use App\Security\AccountCreation;
use App\Timetable\WorkbookFormat;
use Symfony\Component\HttpFoundation\File\UploadedFile;
use App\Security\AccountDirectory;
use App\Security\PortalVoter;
use EasyCorp\Bundle\EasyAdminBundle\Attribute\AdminRoute;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Security\Http\Attribute\IsGranted;

final class AccountController extends AbstractController
{
    private const SCHOOL_FILTER_TYPES = [AccountType::Coordinator, AccountType::Faculty, AccountType::Student];

    #[AdminRoute('/accounts', 'accounts', options: ['methods' => ['GET']])]
    #[IsGranted(PortalVoter::ACCOUNT_DIRECTORY)]
    public function accounts(Request $request, TimetableService $timetable, AccountDirectory $directory): Response
    {
        $tabs = array_values(array_filter(
            AccountType::cases(),
            fn (AccountType $type): bool => $this->isGranted(PortalVoter::ACCOUNT_DIRECTORY, $type),
        ));
        $requested = $request->query->getString('type');
        $type = $requested === '' ? $tabs[0] : AccountType::tryFrom($requested);
        if ($type === null) {
            throw $this->createNotFoundException('Unknown account type.');
        }
        $this->denyAccessUnlessGranted(PortalVoter::ACCOUNT_DIRECTORY, $type);

        $canManage = $this->isGranted(PortalVoter::GLOBAL_ADMIN);
        $schoolFilter = in_array($type, self::SCHOOL_FILTER_TYPES, true);
        $filters = array_filter([
            'school_id' => $schoolFilter ? $request->query->getString('school_id') : '',
            'status' => $request->query->getString('status'),
        ], static fn (string $value): bool => $value !== '');
        $schoolTabs = array_map(static fn (AccountType $tab): string => $tab->value, self::SCHOOL_FILTER_TYPES);

        return $this->render('portal/accounts.html.twig', [
            'accounts' => $directory->list(['type' => $type->value] + $filters),
            'type' => $type,
            'tabs' => $tabs,
            'can_manage' => $canManage,
            'can_create' => $this->isGranted(PortalVoter::ACCOUNT_CREATE),
            'filters' => $filters,
            'schools' => $schoolFilter && $canManage ? $timetable->read('/schools') : [],
            'school_tabs' => $schoolTabs,
            'search' => $request->query->getString('q'),
        ]);
    }

    #[AdminRoute('/accounts/new', 'account_new', options: ['methods' => ['GET', 'POST']])]
    #[AdminRoute('/accounts/{id}/edit', 'account_edit', options: [
        'methods' => ['GET', 'POST'], 'requirements' => ['id' => '[0-9]+'],
    ])]
    #[IsGranted(PortalVoter::ACCOUNT_CREATE)]
    public function account(Request $request, TimetableService $timetable, AccountDirectory $directory, AccountCreation $creation, ?int $id = null): Response
    {
        if ($id !== null) {
            $this->denyAccessUnlessGranted(PortalVoter::GLOBAL_ADMIN);
        }
        $canCreateGlobal = $this->isGranted(PortalVoter::GLOBAL_ADMIN);
        $type = AccountType::Student;
        $values = [
            'username' => '', 'full_name' => '', 'school_id' => null,
            'faculty_employee_id' => null, 'student_enrollment_number' => null, 'is_active' => true, 'keycloak_subject' => '',
        ];
        if ($id !== null) {
            $accountsById = array_column($directory->all(), null, 'id');
            $values = $accountsById[$id] ?? throw $this->createNotFoundException('Account not found.');
            $type = AccountType::fromRecord($values);
        } elseif ($request->query->getString('type') !== '') {
            $type = AccountType::tryFrom($request->query->getString('type'))
                ?? throw $this->createNotFoundException('Unknown account type.');
            if (!$canCreateGlobal && $type->role() === 'ADMIN') {
                $type = AccountType::Faculty;
            }
        }
        $backType = $type;

        $error = null;
        if ($request->isMethod('POST')) {
            $form = $request->request;
            if ($id === null) {
                $password = $form->getString('password');
                $administratorPassword = $form->getString('administrator_password');
                $form->remove('password');
                $form->remove('administrator_password');
            }
            if (!$this->isCsrfTokenValid('account-'.$id, $form->getString('_token'))) {
                throw $this->createAccessDeniedException('The account form expired.');
            }
            $submittedType = AccountType::tryFrom($form->getString('type'));
            $type = $submittedType ?? $type;
            $schoolId = ($type->requiresSchool() || ($id === null && $type === AccountType::Student)) ? $form->filter('school_id', null, FILTER_VALIDATE_INT, [
                'flags' => FILTER_NULL_ON_FAILURE,
                'options' => ['min_range' => 1, 'max_range' => 2147483647],
            ]) : null;
            $values = [
                'username' => trim($form->getString('username')),
                'full_name' => trim($form->getString('full_name')),
                'role' => $type->role(),
                'school_id' => $schoolId,
                'faculty_employee_id' => $type === AccountType::Faculty ? $form->getString('faculty_employee_id') : null,
                'student_enrollment_number' => $type === AccountType::Student ? trim($form->getString('student_enrollment_number')) : null,
                'is_active' => $form->getBoolean('is_active'),
                'keycloak_subject' => trim($form->getString('keycloak_subject')),
                'email' => trim($form->getString('email')),
            ];
            try {
                if ($submittedType === null || $values['username'] === '' || mb_strlen($values['username']) > 100
                    || mb_strlen($values['full_name']) > 150) {
                    throw new \InvalidArgumentException('Choose an account type and enter a valid username and name.');
                }
                if ($type->requiresSchool() && !$values['school_id']) {
                    throw new \InvalidArgumentException('Select a school for this account.');
                }
                if ($type === AccountType::Faculty && !$values['faculty_employee_id']) {
                    throw new \InvalidArgumentException('Select a faculty member.');
                }
                if ($id === null) {
                    $creation->create([$values + ['account_type' => $type->value, 'password' => $password]], $administratorPassword);
                } else {
                    unset($values['email']);
                    $directory->save($id, $values);
                }
                $this->addFlash('success', $id === null ? 'Account created.' : 'Account updated.');

                return $this->redirectToRoute('admin_accounts', ['type' => $type->value], Response::HTTP_SEE_OTHER);
            } catch (HttpExceptionInterface|\InvalidArgumentException $exception) {
                $error = $exception->getMessage();
            }
        }

        return $this->render('portal/account.html.twig', [
            'account' => $values, 'id' => $id, 'types' => array_values(array_filter(
                AccountType::cases(), static fn (AccountType $kind): bool => $canCreateGlobal || $kind->role() !== 'ADMIN',
            )), 'error' => $error,
            'type' => $type, 'back_type' => $backType,
            'schools' => $timetable->read('/schools'),
            'faculty' => $timetable->read('/faculty'),
        ]);
    }
    #[AdminRoute('/accounts/import', 'account_import', options: ['methods' => ['GET', 'POST']])]
    #[IsGranted(PortalVoter::ACCOUNT_CREATE)]
    public function importAccounts(Request $request, WorkbookFormat $format, AccountCreation $creation): Response
    {
        $error = null;
        $issues = [];
        if ($request->isMethod('POST')) {
            $administratorPassword = $request->request->getString('administrator_password');
            $request->request->remove('administrator_password');
            if (!$this->isCsrfTokenValid('account-import', $request->request->getString('_token'))) {
                throw $this->createAccessDeniedException('The account import form expired.');
            }
            $file = $request->files->get('workbook');
            if (!$file instanceof UploadedFile || !$file->isValid() || $file->getSize() > 2 * 1024 * 1024) {
                $error = 'Choose an Excel workbook up to 2 MB.';
            } else {
                try {
                    [$records, $issues] = $format->parse($file->getPathname(), 'workbook_accounts');
                    if (!$issues) {
                        $count = $creation->create($records['Accounts'], $administratorPassword);
                        $this->addFlash('success', $count === 1 ? 'Account created.' : "$count accounts created.");

                        return $this->redirectToRoute('admin_accounts', status: Response::HTTP_SEE_OTHER);
                    }
                } catch (HttpExceptionInterface $exception) {
                    $error = $exception->getMessage();
                }
            }
        }

        return $this->render('portal/account_import.html.twig', [
            'error' => $error, 'issues' => $issues,
            'can_create_global' => $this->isGranted(PortalVoter::GLOBAL_ADMIN),
        ]);
    }

    #[AdminRoute('/accounts/import/template', 'account_import_template', options: ['methods' => ['GET']])]
    #[IsGranted(PortalVoter::ACCOUNT_CREATE)]
    public function template(WorkbookFormat $format): Response
    {
        return $format->download([], 'timetable_accounts_template.xlsx', 'workbook_accounts');
    }

}
