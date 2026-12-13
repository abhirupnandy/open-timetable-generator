<?php

namespace App\Security;

use Psr\Log\LoggerInterface;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\ServiceUnavailableHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Contracts\HttpClient\Exception\ExceptionInterface;
use Symfony\Contracts\HttpClient\HttpClientInterface;

final readonly class KeycloakAccountGateway
{
    public function __construct(
        #[Autowire(service: 'app.keycloak_http')] private HttpClientInterface $http,
        private KeycloakRealms $realms,
        private LoggerInterface $logger,
        #[Autowire('%env(KEYCLOAK_PROVISIONING_CLIENT_ID)%')] private string $clientId,
        #[Autowire('%env(KEYCLOAK_PROVISIONING_CLIENT_SECRET)%')] private string $clientSecret,
    ) {
    }

    public function appToken(): array
    {
        if ($this->clientSecret === '') {
            throw new ServiceUnavailableHttpException(null, 'Keycloak account provisioning is unavailable.');
        }

        return $this->token($this->realms->primaryIssuer(), ['grant_type' => 'client_credentials'],
            [$this->clientId, $this->clientSecret]);
    }

    public function masterToken(string $username, string $subject, #[\SensitiveParameter] string $password): array
    {
        if ($password === '') {
            throw new UnprocessableEntityHttpException('Enter your current Keycloak administrator password.');
        }

        $issuer = $this->realms->accountIssuer(AccountType::GlobalAdmin);
        $token = $this->token($issuer, [
            'grant_type' => 'password', 'client_id' => 'admin-cli', 'username' => $username, 'password' => $password, 'scope' => 'openid',
        ]);
        // The credential exchange was against the configured master issuer.
        $encoded = explode('.', $token['identity'])[1] ?? '';
        $body = base64_decode(strtr($encoded, '-_', '+/'), true);
        $claims = $body === false ? null : json_decode($body, true);
        if (($claims['sub'] ?? null) !== $subject || ($claims['iss'] ?? null) !== $issuer) {
            throw new UnprocessableEntityHttpException('Reauthenticate as your linked Keycloak administrator.');
        }

        return $token;
    }

    public function create(
        string $issuer,
        #[\SensitiveParameter] string $token,
        array $profile,
        array $groups,
        #[\SensitiveParameter] string $password,
    ): string {
        $response = $this->http->request('POST', $this->usersUrl($issuer), [
            'auth_bearer' => $token,
            'json' => $profile + [
                'groups' => $groups,
                'credentials' => [['type' => 'password', 'value' => $password, 'temporary' => false]],
            ],
            'max_redirects' => 0,
            'timeout' => 8,
        ]);
        try {
            $status = $response->getStatusCode();
            if ($status === 409) {
                throw new ConflictHttpException('That username or email already exists in Keycloak.');
            }
            if ($status === 400) {
                throw new UnprocessableEntityHttpException('Keycloak rejected the account details or password.');
            }
            $location = $response->getHeaders(false)['location'][0] ?? '';
        } catch (ExceptionInterface $error) {
            throw new ServiceUnavailableHttpException(null, 'Keycloak could not create the account.', $error);
        }
        if ($status !== 201 || !preg_match('~/([a-zA-Z0-9._:-]{1,255})$~D', $location, $matches)) {
            throw new ServiceUnavailableHttpException(null, 'Keycloak could not create the account.');
        }

        return $matches[1];
    }

    public function verifyGroups(string $issuer, #[\SensitiveParameter] string $token, string $subject, array $groups): void
    {
        $url = $this->usersUrl($issuer).'/'.rawurlencode($subject).'/groups';
        try {
            $assigned = $this->http->request('GET', $url, [
                'auth_bearer' => $token, 'max_redirects' => 0, 'timeout' => 8,
            ])->toArray();
        } catch (ExceptionInterface $error) {
            throw new ServiceUnavailableHttpException(null, 'Keycloak group memberships could not be confirmed.', $error);
        }
        if (array_diff($groups, array_column($assigned, 'path'))) {
            throw new UnprocessableEntityHttpException('The required Keycloak group is missing. Check the school’s Keycloak setup.');
        }
    }

    public function undoCreate(string $issuer, #[\SensitiveParameter] string $token, string $subject): void
    {
        try {
            $response = $this->http->request('DELETE', $this->usersUrl($issuer).'/'.rawurlencode($subject), [
                'auth_bearer' => $token, 'max_redirects' => 0, 'timeout' => 8,
            ]);
            if (in_array($response->getStatusCode(), [204, 404], true)) {
                return;
            }
        } catch (ExceptionInterface) {
        }
        $this->reportPendingCleanup($issuer, $subject);
    }

    public function reportPendingCleanup(string $issuer, string $subject): void
    {
        $this->logger->error('A Keycloak account created during a failed timetable import needs cleanup.',
            ['issuer' => $issuer, 'subject' => $subject]);
    }

    private function usersUrl(string $issuer): string
    {
        $position = strrpos($issuer, '/realms/');
        if ($position === false) {
            throw new ServiceUnavailableHttpException(null, 'Keycloak account provisioning is unavailable.');
        }

        return substr($issuer, 0, $position).'/admin'.substr($issuer, $position).'/users';
    }

    private function token(string $issuer, #[\SensitiveParameter] array $body, #[\SensitiveParameter] ?array $auth = null): array
    {
        $options = ['body' => $body, 'max_redirects' => 0, 'timeout' => 8];
        if ($auth !== null) {
            $options['auth_basic'] = $auth;
        }
        try {
            $response = $this->http->request('POST', $issuer.'/protocol/openid-connect/token', $options);
            $status = $response->getStatusCode();
            if ($auth === null && in_array($status, [400, 401], true)) {
                throw new UnprocessableEntityHttpException('The current Keycloak administrator password was rejected.');
            }
            $data = $status === 200 ? $response->toArray() : [];
        } catch (ExceptionInterface $error) {
            throw new ServiceUnavailableHttpException(null, 'Keycloak account provisioning is unavailable.', $error);
        }

        if (!is_string($data['access_token'] ?? null) || !is_int($data['expires_in'] ?? null)) {
            throw new ServiceUnavailableHttpException(null, 'Keycloak account provisioning is unavailable.');
        }

        return [
            'value' => $data['access_token'],
            'identity' => is_string($data['id_token'] ?? null) ? $data['id_token'] : '',
            'expires' => time() + $data['expires_in'],
        ];
    }
}
