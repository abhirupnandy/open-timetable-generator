<?php

namespace App\Security;

use Symfony\Component\Security\Http\AccessToken\AccessTokenHandlerInterface;
use Symfony\Component\Security\Http\Authenticator\Passport\Badge\UserBadge;

final readonly class KeycloakTokenHandler implements AccessTokenHandlerInterface
{
    public function __construct(private KeycloakRealms $realms, private AccountProvider $accounts)
    {
    }

    public function getUserBadgeFrom(#[\SensitiveParameter] string $accessToken): UserBadge
    {
        $identity = $this->realms->bearerIdentity($accessToken);
        $account = $this->accounts->loadKeycloakAccount($identity);

        return new UserBadge($account->getUserIdentifier(), static fn () => $account);
    }
}
