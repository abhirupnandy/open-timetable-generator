<?php

namespace App\Controller;

use App\Security\KeycloakClient;
use App\Security\KeycloakRealms;
use App\Security\PortalVoter;
use EasyCorp\Bundle\EasyAdminBundle\Attribute\AdminRoute;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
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
    public function login(AuthenticationUtils $authentication, KeycloakClient $keycloak): Response
    {
        if ($this->getUser()) {
            return $this->redirectToRoute('admin_timetable');
        }

        if (!$keycloak->enabled()) {
            throw new \Symfony\Component\HttpKernel\Exception\ServiceUnavailableHttpException(null, 'Keycloak sign-in is unavailable.');
        }

        return $this->render('security/login.html.twig', [
            'last_username' => $authentication->getLastUsername(),
            'error' => $authentication->getLastAuthenticationError(),
            'keycloak_redirect' => $keycloak->enabled() && !$keycloak->passwordFormEnabled(),
        ]);
    }

    #[Route('/login/keycloak', name: 'app_keycloak_start', methods: ['POST'])]
    public function keycloakStart(Request $request, KeycloakClient $keycloak): Response
    {
        if (!$keycloak->enabled() || $keycloak->passwordFormEnabled()) {
            throw $this->createNotFoundException();
        }
        if (!$this->isCsrfTokenValid('keycloak-login', $request->request->getString('_csrf_token'))) {
            throw $this->createAccessDeniedException('The sign-in form expired.');
        }
        if ($request->getSchemeAndHttpHost() !== $keycloak->portal()) {
            return $this->redirect($keycloak->portal().'/login');
        }

        return $this->redirect($keycloak->begin($request->getSession()));
    }

    #[Route('/login/keycloak/callback', name: 'app_keycloak_callback', methods: ['GET'])]
    public function keycloakCallback(): Response
    {
        throw $this->createNotFoundException();
    }

    #[AdminRoute('/password', 'password', options: ['methods' => ['GET']])]
    #[IsGranted(PortalVoter::TIMETABLE)]
    public function password(Request $request, KeycloakRealms $realms): Response
    {
        $identity = $request->getSession()->get(KeycloakClient::SESSION);

        return $this->redirect($realms->client($identity['issuer'])->accountUrl());
    }

    #[Route('/logout', name: 'app_logout', methods: ['POST'])]
    public function logout(): never
    {
        throw new \LogicException('The firewall handles logout.');
    }
}
