<?php

namespace App\Controller;

use App\Api\TimetableApi;
use App\Security\PortalVoter;
use EasyCorp\Bundle\EasyAdminBundle\Attribute\AdminRoute;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Routing\Attribute\Route;
use Symfony\Component\Security\Http\Attribute\IsGranted;
use Symfony\Component\Security\Http\Authentication\AuthenticationUtils;

final class SecurityController extends AbstractController
{
    #[Route('/', name: 'app_home', methods: ['GET'])]
    public function home(): Response
    {
        return $this->redirectToRoute('admin_timetable');
    }

    #[Route('/login', name: 'app_login', methods: ['GET', 'POST'])]
    public function login(AuthenticationUtils $authentication): Response
    {
        if ($this->getUser()) {
            return $this->redirectToRoute('admin_timetable');
        }

        return $this->render('security/login.html.twig', [
            'last_username' => $authentication->getLastUsername(),
            'error' => $authentication->getLastAuthenticationError(),
        ]);
    }

    #[AdminRoute('/password', 'password', options: ['methods' => ['GET', 'POST']])]
    #[IsGranted(PortalVoter::TIMETABLE)]
    public function password(Request $request, TimetableApi $api): Response
    {
        $error = null;
        if ($request->isMethod('POST')) {
            $form = $request->request;
            if (!$this->isCsrfTokenValid('password', $form->getString('_token'))) {
                throw $this->createAccessDeniedException('The password form expired.');
            }
            try {
                $api->changePassword($form->getString('current_password'), $form->getString('new_password'));
                $this->addFlash('success', 'Password updated.');

                return $this->redirectToRoute('admin_timetable');
            } catch (HttpExceptionInterface $exception) {
                $error = $exception->getMessage();
            }
        }

        return $this->render('portal/password.html.twig', ['error' => $error]);
    }

    #[Route('/logout', name: 'app_logout', methods: ['POST'])]
    public function logout(): never
    {
        throw new \LogicException('The firewall handles logout.');
    }
}
