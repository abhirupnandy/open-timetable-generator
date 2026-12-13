<?php

namespace App\Security;

use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\Routing\Generator\UrlGeneratorInterface;
use Symfony\Component\Security\Core\Authentication\Token\TokenInterface;
use Symfony\Component\Security\Core\Exception\AuthenticationException;
use Symfony\Component\Security\Core\Exception\CustomUserMessageAuthenticationException;
use Symfony\Component\Security\Core\Exception\UserNotFoundException;
use Symfony\Component\Security\Http\Authenticator\AbstractAuthenticator;
use Symfony\Component\Security\Http\Authenticator\Passport\Badge\CsrfTokenBadge;
use Symfony\Component\Security\Http\Authenticator\Passport\Badge\UserBadge;
use Symfony\Component\Security\Http\Authenticator\Passport\Passport;
use Symfony\Component\Security\Http\Authenticator\Passport\SelfValidatingPassport;
use Symfony\Component\Security\Http\SecurityRequestAttributes;
use Symfony\Component\Security\Http\EntryPoint\AuthenticationEntryPointInterface;

final class KeycloakAuthenticator extends AbstractAuthenticator implements AuthenticationEntryPointInterface
{
    public function __construct(
        private readonly KeycloakClient $keycloak,
        private readonly AccountProvider $accounts,
        private readonly UrlGeneratorInterface $urls,
    ) {
    }

    public function start(Request $request, ?AuthenticationException $authException = null): Response
    {
        return new RedirectResponse($this->urls->generate('app_login'));
    }

    public function supports(Request $request): bool
    {
        if (!$this->keycloak->enabled()) {
            return false;
        }
        $route = $request->attributes->get('_route');

        return $this->keycloak->passwordFormEnabled()
            ? $route === 'app_login' && $request->isMethod('POST')
            : $route === 'app_keycloak_callback';
    }

    public function authenticate(Request $request): Passport
    {
        if ($this->keycloak->passwordFormEnabled()) {
            $username = trim($request->request->getString('_username'));
            $password = $request->request->getString('_password');
            $request->request->remove('_password');
            $request->getSession()->set(SecurityRequestAttributes::LAST_USERNAME, $username);

            return new SelfValidatingPassport(
                new UserBadge($username, fn (string $identifier): Account =>
                    $this->account($request, $this->accounts->passwordClient($identifier)->passwordIdentity($identifier, $password))),
                [new CsrfTokenBadge('login', $request->request->getString('_csrf_token'))],
            );
        }
        $identity = $this->keycloak->complete(
            $request->getSession(),
            $request->query->getString('state'),
            $request->query->getString('code'),
            $request->query->getString('iss'),
        );
        $account = $this->account($request, $identity);

        return new SelfValidatingPassport(new UserBadge($account->username, static fn () => $account));
    }

    private function account(Request $request, array $identity): Account
    {
        try {
            $account = $this->accounts->loadKeycloakAccount($identity);
        } catch (UserNotFoundException) {
            throw new CustomUserMessageAuthenticationException(
                'This Keycloak identity has no matching timetable access. Contact your timetable administrator.',
            );
        }
        $request->attributes->set(KeycloakClient::SESSION, $identity);

        return $account;
    }

    public function onAuthenticationSuccess(Request $request, TokenInterface $token, string $firewallName): Response
    {
        $session = $request->getSession();
        $session->set(KeycloakClient::SESSION, $request->attributes->get(KeycloakClient::SESSION));
        $this->accounts->markLogin($token->getUser());

        return new RedirectResponse($this->urls->generate('admin_timetable'));
    }

    public function onAuthenticationFailure(Request $request, AuthenticationException $exception): Response
    {
        $request->getSession()->set(SecurityRequestAttributes::AUTHENTICATION_ERROR, $exception);

        return new RedirectResponse($this->urls->generate('app_login'));
    }
}
