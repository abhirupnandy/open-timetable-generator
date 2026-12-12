<?php

namespace App\Security;

use App\Api\TimetableApi;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpFoundation\Session\FlashBagAwareSessionInterface;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Routing\Generator\UrlGeneratorInterface;
use Symfony\Component\Security\Core\Authentication\Token\TokenInterface;
use Symfony\Component\Security\Core\Exception\BadCredentialsException;
use Symfony\Component\Security\Core\Exception\CustomUserMessageAuthenticationException;
use Symfony\Component\Security\Http\Authenticator\AbstractLoginFormAuthenticator;
use Symfony\Component\Security\Http\Authenticator\Passport\Badge\CsrfTokenBadge;
use Symfony\Component\Security\Http\Authenticator\Passport\Badge\UserBadge;
use Symfony\Component\Security\Http\Authenticator\Passport\Passport;
use Symfony\Component\Security\Http\Authenticator\Passport\SelfValidatingPassport;
use Symfony\Component\Security\Http\SecurityRequestAttributes;

final class LoginAuthenticator extends AbstractLoginFormAuthenticator
{
    public function __construct(
        private readonly TimetableApi $api,
        private readonly UrlGeneratorInterface $urls,
    ) {
    }

    protected function getLoginUrl(Request $request): string
    {
        return $this->urls->generate('app_login');
    }

    public function authenticate(Request $request): Passport
    {
        $username = trim($request->request->getString('_username'));
        $request->getSession()->set(SecurityRequestAttributes::LAST_USERNAME, $username);

        return new SelfValidatingPassport(
            new UserBadge($username, function (string $identifier) use ($request): Account {
                try {
                    [$profile, $token] = $this->api->login($identifier, $request->request->getString('_password'));
                } catch (HttpExceptionInterface $exception) {
                    if ($exception->getStatusCode() === 401) {
                        throw new BadCredentialsException('Wrong username or password.', previous: $exception);
                    }

                    throw new CustomUserMessageAuthenticationException('The timetable service is unavailable.');
                }
                $request->attributes->set(TimetableApi::SESSION_TOKEN, $token);

                return Account::fromApi($profile);
            }),
            [new CsrfTokenBadge('login', $request->request->getString('_csrf_token'))],
        );
    }

    public function onAuthenticationSuccess(Request $request, TokenInterface $token, string $firewallName): ?Response
    {
        $session = $request->getSession();
        $session->set(TimetableApi::SESSION_TOKEN, $request->attributes->get(TimetableApi::SESSION_TOKEN));
        if ($session instanceof FlashBagAwareSessionInterface) {
            $session->getFlashBag()->add('success', 'Signed in.');
        }

        return new RedirectResponse($this->urls->generate('admin_timetable'));
    }
}
