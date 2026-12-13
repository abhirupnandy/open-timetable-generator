<?php

use App\Security\AccountType;
use App\Security\KeycloakClient;
use Firebase\JWT\JWT;
use Symfony\Component\Cache\Adapter\ArrayAdapter;
use Symfony\Component\HttpClient\MockHttpClient;
use Symfony\Component\HttpClient\Response\MockResponse;
use Symfony\Component\HttpFoundation\Session\Session;
use Symfony\Component\HttpFoundation\Session\Storage\MockArraySessionStorage;
use Symfony\Component\Security\Core\Exception\CustomUserMessageAuthenticationException;

require dirname(__DIR__).'/vendor/autoload.php';

function check(bool $condition, string $message): void
{
    if (!$condition) {
        throw new RuntimeException($message);
    }
}

$issuer = 'https://keycloak.example.test/realms/timetable';
$private = openssl_pkey_new(['private_key_bits' => 2048, 'private_key_type' => OPENSSL_KEYTYPE_RSA]);
openssl_pkey_export($private, $privatePem);
$pub = openssl_pkey_get_details($private)['rsa'];
$b64 = static fn (string $bytes): string => rtrim(strtr(base64_encode($bytes), '+/', '-_'), '=');
$jwks = ['keys' => [[
    'kty' => 'RSA', 'kid' => 'test', 'alg' => 'RS256', 'use' => 'sig',
    'n' => $b64($pub['n']), 'e' => $b64($pub['e']),
]]];
$tokens = static function (string $subject, string $audience, ?string $nonce) use ($issuer, $privatePem): array {
    $claims = [
        'iss' => $issuer, 'sub' => $subject, 'azp' => 'timetable-portal',
        'iat' => time(), 'exp' => time() + 60,
    ];
    $id = $claims + ['typ' => 'ID', 'aud' => 'timetable-portal'];
    if ($nonce !== null) {
        $id['nonce'] = $nonce;
    }
    return [
        'id_token' => JWT::encode($id, $privatePem, 'RS256', 'test'),
        'access_token' => JWT::encode($claims + [
            'typ' => 'Bearer', 'aud' => $audience,
            'groups' => ['/faculty', '/schools/SOAI/accounts', 3],
            'resource_access' => ['timetable-portal' => ['roles' => ['FACULTY']]],
        ], $privatePem, 'RS256', 'test'),
        'refresh_token' => 'rotate-me',
    ];
};
$nonce = $challenge = null;
$audience = 'timetable-api';
$subject = 'linked-user';
$exchanges = 0;
$client = new KeycloakClient(new MockHttpClient(static function (string $method, string $url, array $options) use (
    &$exchanges, &$nonce, &$challenge, &$audience, &$subject, $jwks, $tokens, $b64
): MockResponse {
    if ($method === 'GET' && str_ends_with($url, '/certs')) {
        return new MockResponse(json_encode($jwks));
    }
    check($method === 'POST' && str_ends_with($url, '/token'), 'Unexpected OIDC request');
    parse_str($options['body'], $form);
    if ($form['grant_type'] === 'authorization_code') {
        check($challenge === $b64(hash('sha256', $form['code_verifier'], true)), 'Incorrect PKCE verifier');
    } elseif ($form['grant_type'] === 'refresh_token') {
        check($form['refresh_token'] === 'rotate-me', 'Incorrect refresh token');
    } else {
        check($form['grant_type'] === 'password' && $form['scope'] === 'openid'
            && $form['username'] === 'faculty-user' && $form['password'] === 'test-password',
            'Incorrect server-side password exchange');
    }
    ++$exchanges;

    return new MockResponse(json_encode($tokens($subject, $audience,
        $form['grant_type'] === 'authorization_code' ? $nonce : null)));
}), new ArrayAdapter(), $issuer, 'timetable-portal', 'client-secret', 'timetable-api', 'https://portal.example.test');
$session = new Session(new MockArraySessionStorage());
$start = static function () use ($client, $session, &$nonce, &$challenge): string {
    parse_str(parse_url($client->begin($session), PHP_URL_QUERY), $params);
    check($params['code_challenge_method'] === 'S256', 'PKCE S256 was not selected');
    $nonce = $params['nonce'];
    $challenge = $params['code_challenge'];
    return $params['state'];
};
$state = $start();
try {
    $client->complete($session, 'incorrect', 'code', $issuer);
    throw new RuntimeException('Bad state was accepted');
} catch (CustomUserMessageAuthenticationException) {
    check($exchanges === 0, 'An invalid state was exchanged');
}
$state = $start();
$received = $client->complete($session, $state, 'code', $issuer);
check($received['subject'] === 'linked-user', 'Identity was not returned');
check($received['groups'] === ['/faculty', '/schools/SOAI/accounts'], 'Signed Keycloak groups were not returned');
check($received['roles'] === ['FACULTY'], 'Verified Keycloak client roles were not returned');
$state = $start();
$nonce = 'incorrect';
try {
    $client->complete($session, $state, 'code', $issuer);
    throw new RuntimeException('Bad nonce was accepted');
} catch (CustomUserMessageAuthenticationException) {
}
$state = $start();
$audience = 'other-api';
try {
    $client->complete($session, $state, 'code', $issuer);
    throw new RuntimeException('Bad audience was accepted');
} catch (CustomUserMessageAuthenticationException) {
}
$audience = 'timetable-api';
$received['expires'] = 0;
$session->set(KeycloakClient::SESSION, $received);
check($client->resume($session)['subject'] === $subject, 'Refresh failed');
$session->set(KeycloakClient::SESSION, $received);
$subject = 'different-user';
try {
    $client->resume($session);
    throw new RuntimeException('Refresh changed identity');
} catch (CustomUserMessageAuthenticationException) {
    check(!$session->has(KeycloakClient::SESSION), 'Rejected refresh did not clear the session');
}
echo "Keycloak authorization, PKCE, state, nonce, audience, and refresh verified.\n";

$direct = new KeycloakClient(
    new MockHttpClient(static function (string $method, string $url, array $options) use ($jwks, $tokens): MockResponse {
        if ($method === 'GET' && str_ends_with($url, '/certs')) {
            return new MockResponse(json_encode($jwks));
        }
        check($method === 'POST' && str_ends_with($url, '/token'), 'Unexpected request from the password form');
        parse_str($options['body'], $form);
        check($form === [
            'grant_type' => 'password', 'scope' => 'openid',
            'username' => 'faculty-user', 'password' => 'test-password',
        ], 'Incorrect server-side password exchange');
        return new MockResponse(json_encode($tokens('linked-user', 'timetable-api', null)));
    }),
    new ArrayAdapter(),
    $issuer,
    'timetable-portal',
    'client-secret',
    'timetable-api',
    'https://portal.example.test',
    true,
);
check($direct->passwordIdentity('faculty-user', 'test-password')['roles'] === ['FACULTY'],
    'Password sign-in did not return the verified Keycloak role');
$access = $tokens('linked-user', 'timetable-api', null);
check($client->bearerIdentity($access['access_token'])['roles'] === ['FACULTY'], 'Bearer role was not verified');
foreach ([$access['id_token'], $tokens('linked-user', 'other-api', null)['access_token'], 'forged'] as $invalid) {
    try {
        $client->bearerIdentity($invalid);
        throw new RuntimeException('Invalid bearer credentials were accepted');
    } catch (CustomUserMessageAuthenticationException) {
    }
}

check(AccountType::SchoolAdmin->permitsKeycloakGroup(['/school-admins', '/schools/SOAI/school-admins'], 'SOAI'),
    'The matching school administrator group was rejected');
check(!AccountType::SchoolAdmin->permitsKeycloakGroup(['/school-admins', '/schools/OTHER/school-admins'], 'SOAI'),
    'A different school group was accepted');
check(!AccountType::GlobalAdmin->permitsKeycloakGroup(['/school-admins'], null),
    'The school administrator group granted global access');
check(!AccountType::Faculty->permitsKeycloakGroup(['/extra/faculty'], 'SOAI'),
    'A nested group with the same name granted portal access');
