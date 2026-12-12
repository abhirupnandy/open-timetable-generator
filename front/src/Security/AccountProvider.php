<?php

namespace App\Security;

use App\Api\TimetableApi;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Security\Core\Exception\UnsupportedUserException;
use Symfony\Component\Security\Core\Exception\UserNotFoundException;
use Symfony\Component\Security\Core\User\UserInterface;
use Symfony\Component\Security\Core\User\UserProviderInterface;

final readonly class AccountProvider implements UserProviderInterface
{
    public function __construct(private TimetableApi $api)
    {
    }

    public function loadUserByIdentifier(string $identifier): Account
    {
        try {
            $account = Account::fromApi($this->api->json('GET', '/auth/me'));
        } catch (HttpExceptionInterface $exception) {
            if ($exception->getStatusCode() === 401) {
                throw new UserNotFoundException('The timetable session has expired.', previous: $exception);
            }

            throw $exception;
        }
        if ($account->username !== $identifier) {
            throw new UserNotFoundException('The timetable account has changed.');
        }

        return $account;
    }

    public function refreshUser(UserInterface $user): Account
    {
        if (!$user instanceof Account) {
            throw new UnsupportedUserException();
        }

        return $this->loadUserByIdentifier($user->getUserIdentifier());
    }

    public function supportsClass(string $class): bool
    {
        return $class === Account::class;
    }
}
