<?php

namespace App\Security;

use Doctrine\DBAL\Connection;
use Psr\Log\LoggerInterface;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\ServiceUnavailableHttpException;
use Symfony\Component\Security\Core\Authentication\Token\Storage\TokenStorageInterface;
use Symfony\Contracts\HttpClient\Exception\ExceptionInterface;
use Symfony\Contracts\HttpClient\HttpClientInterface;
use Symfony\Contracts\HttpClient\ResponseInterface;

final readonly class KeycloakSchoolProvisioning
{
    public function __construct(
        #[Autowire(service: 'app.keycloak_http')] private HttpClientInterface $http,
        #[Autowire('%kernel.project_dir%')] private string $projectDir,
        private KeycloakRealms $realms,
        private KeycloakAccountGateway $accounts,
        private Connection $db,
        private TokenStorageInterface $tokens,
        private LoggerInterface $logger,
    ) {
    }

    public function synchronize(array $schoolCodes, #[\SensitiveParameter] string $password): \Closure
    {
        $actor = $this->tokens->getToken()?->getUser();
        if (!$actor instanceof Account || $actor->role !== 'ADMIN' || $actor->schoolId !== null) {
            throw new AccessDeniedHttpException();
        }
        $subject = $this->db->fetchOne('SELECT keycloak_subject FROM users WHERE id = ? AND is_active', [$actor->id]);
        if (!is_string($subject) || $subject === '') {
            throw new AccessDeniedHttpException('A linked Keycloak administrator is required.');
        }
        $issuer = $this->realms->primaryIssuer();
        $position = strrpos($issuer, '/realms/');
        if ($position === false || $issuer === $this->realms->accountIssuer(AccountType::GlobalAdmin)) {
            throw new ServiceUnavailableHttpException(null, 'Configure the timetable and master Keycloak realms before seeding.');
        }

        $realm = substr_replace($issuer, '/admin', $position, 0);
        $access = $this->accounts->masterToken($actor->username, $subject, $password);
        $token = $access['value'];
        $created = [];
        $rollback = function () use (&$created, &$token, &$access, $actor, $subject, $password): void {
            try {
                if ($created && $access['expires'] <= time() + 5) {
                    $token = $this->accounts->masterToken($actor->username, $subject, $password)['value'];
                }
            } catch (\Throwable) {
                $this->logger->error('Could not renew Keycloak authorization to roll back school provisioning.',
                    ['resources' => $created]);

                return;
            }
            foreach (array_reverse($created) as $path) {
                try {
                    $this->request('DELETE', $path, $token, [204, 404]);
                } catch (\Throwable) {
                    $this->logger->error('Could not roll back a Keycloak school resource.', ['resource' => $path]);
                }
            }
            $created = [];
        };

        try {
            $realmConfig = $this->request('GET', $realm, $token, [200])->toArray();
            $clients = $this->request('GET', $realm.'/clients?clientId=admin-permissions', $token, [200])->toArray();
            $client = array_column($clients, null, 'clientId')['admin-permissions'] ?? null;
            if (empty($realmConfig['adminPermissionsEnabled']) || $client === null) {
                throw new ServiceUnavailableHttpException(null, 'Set up Keycloak school administration before running the seeder.');
            }
            $server = $realm.'/clients/'.rawurlencode($client['id']).'/authz/resource-server';
            $rolePolicy = 'timetable-school-admin-role-group';
            $roleGroup = $this->request('GET', $realm.'/group-by-path/school-admins', $token, [200])->toArray();
            $this->groupPolicy($server, $rolePolicy, $roleGroup['id'], $token, $created);
            $root = $this->group($realm, 'schools', '', null, $token, $created);
            $permissions = json_decode(file_get_contents($this->projectDir.'/config/keycloak_school_permissions.json'), true, flags: JSON_THROW_ON_ERROR);
            foreach ($schoolCodes as $code) {
                if ($access['expires'] <= time() + 10) {
                    $access = $this->accounts->masterToken($actor->username, $subject, $password);
                    $token = $access['value'];
                }
                $path = '/schools/'.$code;
                $groups = ['school' => $this->group($realm, $code, '/schools', $root, $token, $created)];
                foreach (['school-admins', 'accounts'] as $name) {
                    $groups[$name] = $this->group($realm, $name, $path, $groups['school'], $token, $created);
                }
                $schoolPolicy = 'timetable-'.$code.'-admin-membership';
                $this->groupPolicy($server, $schoolPolicy, $groups['school-admins'], $token, $created);
                foreach ($permissions as $permission) {
                    $this->permission($server, [
                        'name' => 'timetable-'.$code.'-'.$permission['suffix'],
                        'resourceType' => 'Groups',
                        'scopes' => $permission['scopes'],
                        'resources' => [$groups[$permission['group']]],
                        'policies' => [$rolePolicy, $schoolPolicy],
                        'decisionStrategy' => 'UNANIMOUS',
                    ], $token, $created);
                }
            }
        } catch (\Throwable $error) {
            $rollback();
            if ($error instanceof ExceptionInterface) {
                throw new ServiceUnavailableHttpException(null, 'Keycloak returned an invalid response while synchronizing schools.', $error);
            }
            throw $error;
        }

        return $rollback;
    }

    private function group(
        string $realm,
        string $name,
        string $parentPath,
        ?string $parentId,
        #[\SensitiveParameter] string $token,
        array &$created,
    ): string {
        $path = $parentPath.'/'.$name;
        $lookup = $realm.'/group-by-path/'.implode('/', array_map('rawurlencode', explode('/', ltrim($path, '/'))));
        $found = $this->request('GET', $lookup, $token, [200, 404]);
        if ($found->getStatusCode() === 200) {
            return $found->toArray()['id'];
        }

        $endpoint = $realm.'/groups'.($parentId === null ? '' : '/'.rawurlencode($parentId).'/children');
        $response = $this->request('POST', $endpoint, $token, [201, 409], ['name' => $name]);
        if ($response->getStatusCode() === 409) {
            return $this->request('GET', $lookup, $token, [200])->toArray()['id'];
        }
        $location = $response->getHeaders(false)['location'][0] ?? '';
        $groupId = preg_match('~/groups/([a-fA-F0-9-]+)$~D', $location, $matches)
            ? $matches[1] : $this->request('GET', $lookup, $token, [200])->toArray()['id'];
        $created[] = $realm.'/groups/'.rawurlencode($groupId);

        return $groupId;
    }

    private function groupPolicy(
        string $server,
        string $name,
        string $groupId,
        #[\SensitiveParameter] string $token,
        array &$created,
    ): void {
        $definition = [
            'name' => $name,
            'logic' => 'POSITIVE',
            'groups' => [['id' => $groupId, 'extendChildren' => false]],
        ];
        $existing = $this->ensureRule($server, 'policy/group', 'policy', $definition, $token, $created);
        if ($existing === null) {
            return;
        }
        $groups = $existing['groups'] ?? [];
        if ($existing['logic'] !== 'POSITIVE' || count($groups) !== 1 || $groups[0]['id'] !== $groupId
            || !empty($groups[0]['extendChildren'])) {
            throw new ConflictHttpException('Keycloak has a conflicting school group policy. Review '.$name.' before seeding.');
        }
    }

    private function permission(string $server, array $definition, #[\SensitiveParameter] string $token, array &$created): void
    {
        $existing = $this->ensureRule($server, 'permission/scope', 'permission', $definition, $token, $created);
        if ($existing === null) {
            return;
        }
        $path = $server.'/permission/scope/'.rawurlencode($existing['id']);
        if ($existing['decisionStrategy'] !== 'UNANIMOUS' || $existing['resourceType'] !== 'Groups'
            || $existing['logic'] !== 'POSITIVE') {
            throw new ConflictHttpException('Keycloak has a conflicting school permission. Review '.$definition['name'].' before seeding.');
        }
        foreach (['scopes' => 'scopes', 'resources' => 'resources', 'policies' => 'associatedPolicies'] as $key => $relationship) {
            $actual = array_column($this->request('GET', $path.'/'.$relationship, $token, [200])->toArray(), 'name');
            if (array_diff($actual, $definition[$key]) || array_diff($definition[$key], $actual)) {
                throw new ConflictHttpException('Keycloak has a conflicting school permission. Review '.$definition['name'].' before seeding.');
            }
        }
    }

    private function ensureRule(
        string $server,
        string $kind,
        string $collection,
        array $definition,
        #[\SensitiveParameter] string $token,
        array &$created,
    ): ?array {
        $lookup = $server.'/'.$collection.'?'.http_build_query(['name' => $definition['name']]);
        $items = array_column($this->request('GET', $lookup, $token, [200])->toArray(), 'id', 'name');
        $endpoint = $server.'/'.$kind;
        if (isset($items[$definition['name']])) {
            return $this->request('GET', $endpoint.'/'.rawurlencode($items[$definition['name']]), $token, [200])->toArray();
        }
        $response = $this->request('POST', $endpoint, $token, [201, 409], $definition);
        if ($response->getStatusCode() === 409) {
            $existing = array_column($this->request('GET', $lookup, $token, [200])->toArray(), 'id', 'name');
            if (isset($existing[$definition['name']])) {
                $id = rawurlencode($existing[$definition['name']]);

                return $this->request('GET', $endpoint.'/'.$id, $token, [200])->toArray();
            }
            throw new ConflictHttpException('Keycloak has a conflicting school rule. Review '.$definition['name'].' before seeding.');
        }
        $rule = $response->toArray();
        $created[] = $server.'/policy/'.rawurlencode($rule['id']);

        return null;
    }

    private function request(
        string $method,
        string $url,
        #[\SensitiveParameter] string $token,
        array $accepted,
        ?array $body = null,
    ): ResponseInterface {
        try {
            $options = ['auth_bearer' => $token, 'max_redirects' => 0, 'timeout' => 8];
            if ($body !== null) {
                $options['json'] = $body;
            }
            $response = $this->http->request($method, $url, $options);
            if (!in_array($response->getStatusCode(), $accepted, true)) {
                throw new ServiceUnavailableHttpException(null, 'Keycloak could not synchronize the seeded schools.');
            }

            return $response;
        } catch (ExceptionInterface $error) {
            throw new ServiceUnavailableHttpException(null, 'Keycloak could not synchronize the seeded schools.', $error);
        }
    }
}
