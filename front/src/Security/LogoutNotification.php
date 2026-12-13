<?php

namespace App\Security;

use Symfony\Component\EventDispatcher\Attribute\AsEventListener;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Session\FlashBagAwareSessionInterface;
use Symfony\Component\Security\Http\Event\LogoutEvent;

final class LogoutNotification
{
    public function __construct(private readonly KeycloakRealms $realms)
    {
    }

    #[AsEventListener(priority: 128, dispatcher: 'security.event_dispatcher.main')]
    public function logoutKeycloak(LogoutEvent $event): void
    {
        $identity = $event->getRequest()->getSession()->remove(KeycloakClient::SESSION);
        if (!is_string($identity['issuer'] ?? null)) {
            return;
        }
        $keycloak = $this->realms->client($identity['issuer']);
        if ($keycloak->passwordFormEnabled()) {
            if (is_string($identity['refresh'] ?? null)) {
                $keycloak->endPasswordSession($identity['refresh']);
            }
        } elseif (is_string($identity['id'] ?? null)) {
            $event->setResponse(new RedirectResponse($keycloak->logoutUrl($identity['id'])));
        }
    }

    #[AsEventListener(priority: -64, dispatcher: 'security.event_dispatcher.main')]
    public function __invoke(LogoutEvent $event): void
    {
        if ($event->getToken()?->getUser() instanceof Account) {
            $session = $event->getRequest()->getSession();
            if ($session instanceof FlashBagAwareSessionInterface) {
                $session->getFlashBag()->add('success', 'Signed out.');
            }
        }
    }
}
