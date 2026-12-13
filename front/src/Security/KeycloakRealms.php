<?php

namespace App\Security;

use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\Security\Core\Exception\CustomUserMessageAuthenticationException;

final readonly class KeycloakRealms
{
    public function __construct(
        private KeycloakClient $primary,
        #[Autowire(service: 'app.keycloak_master')] private KeycloakClient $master,
    ) {
    }

    public function primaryIssuer(): string
    {
        return $this->primary->issuer();
    }

    public function client(string $issuer): KeycloakClient
    {
        foreach ([$this->primary, $this->master] as $client) {
            if ($client->enabled() && $issuer === $client->issuer()) {
                return $client;
            }
        }

        throw new CustomUserMessageAuthenticationException('A configured Keycloak realm is required.');
    }

    public function accountIssuer(AccountType $type): string
    {
        return $type === AccountType::GlobalAdmin && $this->master->enabled()
            ? $this->master->issuer() : $this->primary->issuer();
    }

    public function bearerIdentity(#[\SensitiveParameter] string $token): array
    {
        // Read the unverified issuer only to select a configured verifier.
        $parts = explode('.', $token, 4);
        if (strlen($token) > 16_384 || count($parts) !== 3) {
            throw new CustomUserMessageAuthenticationException('A valid Keycloak access token is required.');
        }
        $body = base64_decode(strtr($parts[1], '-_', '+/'), true);
        $claims = $body === false ? null : json_decode($body, true);
        $issuer = $claims['iss'] ?? null;
        if (!is_string($issuer)) {
            throw new CustomUserMessageAuthenticationException('A valid Keycloak access token is required.');
        }

        return $this->client($issuer)->bearerIdentity($token);
    }
}
