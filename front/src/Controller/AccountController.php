<?php

namespace App\Controller;

use App\Api\TimetableApi;
use App\Security\AccountType;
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
    public function accounts(Request $request, TimetableApi $api): Response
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
            'accounts' => $api->json('GET', '/users/directory', ['query' => ['type' => $type->value] + $filters]),
            'type' => $type,
            'tabs' => $tabs,
            'can_manage' => $canManage,
            'filters' => $filters,
            'schools' => $schoolFilter && $canManage ? $api->json('GET', '/schools') : [],
            'school_tabs' => $schoolTabs,
            'search' => $request->query->getString('q'),
        ]);
    }

    #[AdminRoute('/accounts/new', 'account_new', options: ['methods' => ['GET', 'POST']])]
    #[AdminRoute('/accounts/{id}/edit', 'account_edit', options: [
        'methods' => ['GET', 'POST'], 'requirements' => ['id' => '[0-9]+'],
    ])]
    #[IsGranted(PortalVoter::GLOBAL_ADMIN)]
    public function account(Request $request, TimetableApi $api, ?int $id = null): Response
    {
        $type = AccountType::Student;
        $values = [
            'username' => '', 'full_name' => '', 'school_id' => null,
            'faculty_employee_id' => null, 'student_enrollment_number' => null, 'is_active' => true,
        ];
        if ($id !== null) {
            $accountsById = array_column($api->json('GET', '/users'), null, 'id');
            $values = $accountsById[$id] ?? throw $this->createNotFoundException('Account not found.');
            $type = AccountType::fromRecord($values);
        } elseif ($request->query->getString('type') !== '') {
            $type = AccountType::tryFrom($request->query->getString('type'))
                ?? throw $this->createNotFoundException('Unknown account type.');
        }
        $backType = $type;

        $error = null;
        if ($request->isMethod('POST')) {
            if (!$this->isCsrfTokenValid('account-'.$id, $request->request->getString('_token'))) {
                throw $this->createAccessDeniedException('The account form expired.');
            }
            $form = $request->request;
            $submittedType = AccountType::tryFrom($form->getString('type'));
            $type = $submittedType ?? $type;
            $schoolId = $type->requiresSchool() ? $form->filter('school_id', null, FILTER_VALIDATE_INT, [
                'flags' => FILTER_NULL_ON_FAILURE,
                'options' => ['min_range' => 1],
            ]) : null;
            $values = [
                'username' => trim($form->getString('username')),
                'full_name' => trim($form->getString('full_name')),
                'role' => $type->role(),
                'school_id' => $schoolId,
                'faculty_employee_id' => $type === AccountType::Faculty ? $form->getString('faculty_employee_id') : null,
                'student_enrollment_number' => $type === AccountType::Student ? trim($form->getString('student_enrollment_number')) : null,
                'is_active' => $form->getBoolean('is_active'),
            ];
            $password = $form->getString('password');
            $payload = $password === '' && $id !== null ? $values : $values + ['password' => $password];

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
                $api->json($id === null ? 'POST' : 'PATCH', $id === null ? '/users' : '/users/'.$id, ['json' => $payload]);
                $this->addFlash('success', $id === null ? 'Account created.' : 'Account updated.');

                return $this->redirectToRoute('admin_accounts', ['type' => $type->value], Response::HTTP_SEE_OTHER);
            } catch (HttpExceptionInterface|\InvalidArgumentException $exception) {
                $error = $exception->getMessage();
            }
        }

        return $this->render('portal/account.html.twig', [
            'account' => $values, 'id' => $id, 'types' => AccountType::cases(), 'error' => $error,
            'type' => $type, 'back_type' => $backType,
            'schools' => $api->json('GET', '/schools'),
            'faculty' => $api->json('GET', '/faculty'),
        ]);
    }
}
