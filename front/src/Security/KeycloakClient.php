<?php

namespace App\Security;

use Firebase\JWT\JWK;
use Firebase\JWT\JWT;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\HttpFoundation\Session\SessionInterface;
use Symfony\Component\Security\Core\Exception\CustomUserMessageAuthenticationException;
use Symfony\Contracts\Cache\CacheInterface;
use Symfony\Contracts\Cache\ItemInterface;
use Symfony\Contracts\HttpClient\Exception\ExceptionInterface;
use Symfony\Contracts\HttpClient\HttpClientInterface;

final readonly class KeycloakClient
{
    public const SESSION = 'timetable_keycloak';
    private const ATTEMPT = 'timetable_keycloak_attempt';
    private const ENDPOINT = '/protocol/openid-connect';

    public function __construct(
        private HttpClientInterface $http,
        private CacheInterface $cache,
        #[Autowire('%env(KEYCLOAK_ISSUER)%')] private string $issuer,
        #[Autowire('%env(KEYCLOAK_CLIENT_ID)%')] private string $clientId,
        #[Autowire('%env(KEYCLOAK_CLIENT_SECRET)%')] private string $secret,
        #[Autowire('%env(KEYCLOAK_API_AUDIENCE)%')] private string $audience,
        #[Autowire('%env(KEYCLOAK_PORTAL_URL)%')] private string $portalUrl,
        #[Autowire('%env(bool:KEYCLOAK_PASSWORD_FORM)%')] private bool $passwordForm = false,
    ) {
    }

    public function enabled(): bool
    {
        return $this->issuer !== '';
    }

    public function passwordFormEnabled(): bool
    {
        return $this->enabled() && $this->passwordForm;
    }

    public function passwordIdentity(string $username, #[\SensitiveParameter] string $password): array
    {
        if (!$this->passwordFormEnabled()) {
            throw new CustomUserMessageAuthenticationException('Use the configured sign-in method.');
        }

        return $this->exchange([
            'grant_type' => 'password',
            'scope' => 'openid',
            'username' => $username,
            'password' => $password,
        ]);
    }

    public function bearerIdentity(#[\SensitiveParameter] string $token): array
    {
        if (!$this->enabled() || $token === '' || strlen($token) > 16_384) {
            throw new CustomUserMessageAuthenticationException('A valid Keycloak access token is required.');
        }
        try {
            $claims = $this->verify($token, $this->audience, 'Bearer');
        } catch (ExceptionInterface|\UnexpectedValueException|\InvalidArgumentException|\DomainException) {
            throw new CustomUserMessageAuthenticationException('A valid Keycloak access token is required.');
        }

        return $this->accessIdentity($claims);
    }

    public function issuer(): string
    {
        return rtrim($this->issuer, '/');
    }

    public function portal(): string
    {
        return rtrim($this->portalUrl, '/');
    }

    public function begin(SessionInterface $session): string
    {
        $attempt = [
            'state' => self::random(),
            'nonce' => self::random(),
            'verifier' => self::random(),
            'expires' => time() + 300,
        ];
        $session->set(self::ATTEMPT, $attempt);

        return $this->url('/auth', [
            'client_id' => $this->clientId,
            'response_type' => 'code',
            'scope' => 'openid',
            'redirect_uri' => $this->redirectUri(),
            'state' => $attempt['state'],
            'nonce' => $attempt['nonce'],
            'code_challenge_method' => 'S256',
            'code_challenge' => self::base64Url(hash('sha256', $attempt['verifier'], true)),
        ]);
    }

    public function complete(SessionInterface $session, string $state, string $code, string $issuer): array
    {
        $attempt = $session->remove(self::ATTEMPT);
        if (!is_array($attempt) || $attempt['expires'] <= time() || $code === ''
            || !hash_equals($attempt['state'], $state) || $issuer !== $this->issuer()
        ) {
            throw new CustomUserMessageAuthenticationException('Sign-in expired. Please try again.');
        }

        return $this->exchange([
            'grant_type' => 'authorization_code',
            'code' => $code,
            'redirect_uri' => $this->redirectUri(),
            'code_verifier' => $attempt['verifier'],
        ], $attempt['nonce']);
    }

    public function resume(SessionInterface $session): array
    {
        $saved = $session->get(self::SESSION);
        if (!is_array($saved) || ($saved['issuer'] ?? null) !== $this->issuer()) {
            throw new CustomUserMessageAuthenticationException('Sign-in expired. Please try again.');
        }
        if (array_key_exists('groups', $saved) && $saved['expires'] > time() + 30) {
            return $saved;
        }
        try {
            $renewed = $this->exchange(['grant_type' => 'refresh_token', 'refresh_token' => $saved['refresh']]);
            if (!hash_equals($saved['subject'], $renewed['subject'])) {
                throw new CustomUserMessageAuthenticationException('Sign-in expired. Please try again.');
            }
        } catch (CustomUserMessageAuthenticationException $error) {
            $session->remove(self::SESSION);
            throw $error;
        }
        $session->set(self::SESSION, $renewed);

        return $renewed;
    }

    public function accountUrl(): string
    {
        return $this->issuer().'/account/';
    }

    public function logoutUrl(string $idToken): string
    {
        return $this->url('/logout', [
            'id_token_hint' => $idToken,
            'client_id' => $this->clientId,
            'post_logout_redirect_uri' => $this->portal().'/login',
        ]);
    }

    public function endPasswordSession(#[\SensitiveParameter] string $refreshToken): void
    {
        try {
            $this->http->request('POST', $this->url('/logout'), [
                'auth_basic' => [$this->clientId, $this->secret],
                'body' => ['refresh_token' => $refreshToken],
                'max_redirects' => 0,
                'timeout' => 5,
            ])->getContent();
        } catch (ExceptionInterface) {
            // Symfony still invalidates the local session if Keycloak is unavailable.
        }
    }

    private function exchange(#[\SensitiveParameter] array $form, ?string $nonce = null): array
    {
        try {
            if ($this->secret === '') {
                throw new \UnexpectedValueException('Unconfigured OIDC client.');
            }
            $response = $this->http->request('POST', $this->url('/token'), [
                'auth_basic' => [$this->clientId, $this->secret],
                'body' => $form,
                'max_redirects' => 0,
                'timeout' => 5,
            ])->toArray();
            $idToken = $this->token($response, 'id_token');
            $accessToken = $this->token($response, 'access_token');
            $id = $this->verify($idToken, $this->clientId, 'ID');
            $access = $this->verify($accessToken, $this->audience, 'Bearer');
            if ($id->sub !== $access->sub || ($nonce !== null && ($id->nonce ?? null) !== $nonce)) {
                throw new \UnexpectedValueException('Mismatched OIDC transaction.');
            }

            return $this->accessIdentity($access) + [
                'access' => $accessToken,
                'refresh' => $this->token($response, 'refresh_token'),
                'id' => $idToken,
                'expires' => min($id->exp, $access->exp),
            ];
        } catch (ExceptionInterface|\UnexpectedValueException|\InvalidArgumentException|\DomainException) {
            if ($form['grant_type'] === 'password') {
                throw new CustomUserMessageAuthenticationException('Sign-in failed. Verify your Keycloak credentials and account status.');
            }
            throw new CustomUserMessageAuthenticationException('Keycloak sign-in could not be completed. Please try again.');
        }
    }

    private function accessIdentity(\stdClass $claims): array
    {
        $resources = $claims->resource_access ?? null;
        $client = is_object($resources) ? ($resources->{$this->clientId} ?? null) : null;
        $roles = is_object($client) ? ($client->roles ?? []) : [];
        $groups = $claims->groups ?? [];

        return [
            'issuer' => $this->issuer(),
            'subject' => $claims->sub,
            'roles' => is_array($roles) ? array_values(array_filter($roles, 'is_string')) : [],
            'groups' => is_array($groups) ? array_values(array_filter($groups, 'is_string')) : [],
        ];
    }

    private function verify(string $token, string $audience, string $type): \stdClass
    {
        $key = 'keycloak-jwks-'.hash('sha256', $this->issuer());
        try {
            $claims = JWT::decode($token, JWK::parseKeySet($this->signingKeys($key)));
        } catch (\UnexpectedValueException $error) {
            // Keycloak can rotate its signing key during the cache lifetime.
            if (!str_contains($error->getMessage(), 'invalid "kid"')) {
                throw $error;
            }
            $this->cache->delete($key);
            $claims = JWT::decode($token, JWK::parseKeySet($this->signingKeys($key)));
        }
        if (($claims->iss ?? null) !== $this->issuer()
            || ($claims->typ ?? null) !== $type
            || ($claims->azp ?? null) !== $this->clientId
            || !in_array($audience, (array) ($claims->aud ?? []), true)
            || !is_string($claims->sub ?? null) || $claims->sub === '' || strlen($claims->sub) > 255
            || !is_int($claims->exp ?? null) || !is_int($claims->iat ?? null) || $claims->iat > time() + 10
        ) {
            throw new \UnexpectedValueException('Invalid OIDC claims.');
        }

        return $claims;
    }

    private function signingKeys(string $key): array
    {
        return $this->cache->get($key, function (ItemInterface $item): array {
            $item->expiresAfter(300);
            $jwks = $this->http->request('GET', $this->url('/certs'), [
                'max_redirects' => 0, 'timeout' => 5,
            ])->toArray();
            return ['keys' => array_values(array_filter($jwks['keys'] ?? [], static fn (array $jwk) =>
                ($jwk['kty'] ?? null) === 'RSA' && ($jwk['alg'] ?? null) === 'RS256'
                && ($jwk['use'] ?? null) === 'sig'))];
        });
    }

    private function token(array $response, string $field): string
    {
        $value = $response[$field] ?? null;
        if (!is_string($value) || $value === '' || strlen($value) > 16_384) {
            throw new \UnexpectedValueException('Invalid OIDC token response.');
        }
        return $value;
    }

    private function url(string $endpoint, array $query = []): string
    {
        return $this->issuer().self::ENDPOINT.$endpoint.($query === [] ? '' : '?'.http_build_query($query, '', '&', PHP_QUERY_RFC3986));
    }

    private function redirectUri(): string
    {
        return $this->portal().'/login/keycloak/callback';
    }

    private static function random(): string
    {
        return self::base64Url(random_bytes(32));
    }

    private static function base64Url(string $bytes): string
    {
        return rtrim(strtr(base64_encode($bytes), '+/', '-_'), '=');
    }
}
