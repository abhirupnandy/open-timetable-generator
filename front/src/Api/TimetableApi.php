<?php

namespace App\Api;

use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\HttpException;
use Symfony\Contracts\HttpClient\Exception\DecodingExceptionInterface;
use Symfony\Contracts\HttpClient\Exception\TransportExceptionInterface;
use Symfony\Contracts\HttpClient\HttpClientInterface;
use Symfony\Contracts\HttpClient\ResponseInterface;

final readonly class TimetableApi
{
    public const SESSION_TOKEN = 'timetable_api_token';

    public function __construct(
        private HttpClientInterface $client,
        private RequestStack $requests,
        private string $baseUrl,
    ) {
    }

    public function login(string $username, string $password): array
    {
        $response = $this->request('POST', '/auth/login', [
            'json' => ['username' => $username, 'password' => $password],
        ], authenticated: false);

        return [$this->readJson($response)['user'], $this->sessionToken($response)];
    }

    public function changePassword(string $currentPassword, string $newPassword): void
    {
        $response = $this->request('POST', '/auth/password', ['json' => [
            'current_password' => $currentPassword,
            'new_password' => $newPassword,
        ]]);
        $this->requests->getSession()->set(self::SESSION_TOKEN, $this->sessionToken($response));
    }

    private function sessionToken(ResponseInterface $response): string
    {
        foreach ($response->getHeaders(false)['set-cookie'] ?? [] as $header) {
            if (preg_match('/^tt_session=([^;]+)/', $header, $matches)) {
                return rawurldecode(trim($matches[1], '"'));
            }
        }

        throw new HttpException(502, 'The timetable service did not return a session.');
    }

    public function json(string $method, string $path, array $options = []): array
    {
        $response = $this->request($method, $path, $options);

        return $response->getStatusCode() === 204 ? [] : $this->readJson($response);
    }

    public function jsonObject(string $method, string $path): \stdClass
    {
        try {
            $response = $this->request($method, $path, []);
            $object = json_decode($response->getContent(), flags: JSON_THROW_ON_ERROR);
        } catch (TransportExceptionInterface) {
            throw new HttpException(503, 'The timetable service is unavailable.');
        } catch (\JsonException) {
            throw new HttpException(502, 'The timetable service returned an invalid response.');
        }

        if (!$object instanceof \stdClass) {
            throw new HttpException(502, 'The timetable service returned an invalid response.');
        }

        return $object;
    }

    public function download(string $path, array $query = []): Response
    {
        try {
            $response = $this->request('GET', $path, ['query' => $query]);
            $headers = $response->getHeaders(false);

            return new Response($response->getContent(), 200, [
                'Content-Type' => $headers['content-type'][0] ?? 'application/octet-stream',
                'Content-Disposition' => $headers['content-disposition'][0] ?? 'attachment',
                'Cache-Control' => 'private, no-store',
                'X-Content-Type-Options' => 'nosniff',
            ]);
        } catch (TransportExceptionInterface) {
            throw new HttpException(503, 'The timetable service is unavailable.');
        }
    }

    private function request(
        string $method,
        string $path,
        array $options,
        bool $authenticated = true,
    ): ResponseInterface {
        $options['max_redirects'] = 0;
        $options['timeout'] = 30;
        if ($authenticated) {
            $token = $this->requests->getSession()->get(self::SESSION_TOKEN);
            if (!is_string($token) || $token === '') {
                throw new HttpException(401, 'Sign in to continue.');
            }
            $options['auth_bearer'] = $token;
        }

        try {
            $response = $this->client->request(
                $method, rtrim($this->baseUrl, '/').'/api/v1'.$path, $options,
            );
            $status = $response->getStatusCode();
            if ($status >= 500 || $status < 200 || ($status >= 300 && $status < 400)) {
                throw new HttpException(502, 'The timetable service could not complete the request.');
            }
            if ($status >= 400) {
                $detail = $response->toArray(false)['detail'] ?? null;
                throw new HttpException($status, is_string($detail) ? $detail : 'The request was rejected.');
            }

            return $response;
        } catch (TransportExceptionInterface) {
            throw new HttpException(503, 'The timetable service is unavailable.');
        } catch (DecodingExceptionInterface) {
            throw new HttpException(502, 'The timetable service returned an invalid response.');
        }
    }

    private function readJson(ResponseInterface $response): array
    {
        try {
            return $response->toArray();
        } catch (TransportExceptionInterface) {
            throw new HttpException(503, 'The timetable service is unavailable.');
        } catch (DecodingExceptionInterface) {
            throw new HttpException(502, 'The timetable service returned an invalid response.');
        }
    }
}
