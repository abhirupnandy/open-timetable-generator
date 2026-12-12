<?php

namespace App\Security;

use Symfony\Component\EventDispatcher\Attribute\AsEventListener;
use Symfony\Component\HttpFoundation\Session\FlashBagAwareSessionInterface;
use Symfony\Component\Security\Http\Event\LogoutEvent;

final class LogoutNotification
{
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
