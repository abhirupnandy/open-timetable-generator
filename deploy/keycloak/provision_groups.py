"""Configure the timetable groups and delegated school account administration."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

APP_REALM = "open-timetable"
APP_CLIENT = "timetable-portal"
MASTER_CLIENT = "timetable-master-portal"
PROVISIONING_CLIENT = "timetable-account-provisioning"
GROUP_ROLES = {
    "global-admins": "ADMIN",
    "school-admins": "ADMIN",
    "coordinators": "COORDINATOR",
    "faculty": "FACULTY",
    "students": "STUDENT",
}
GROUP_MAPPER = {
    "name": "Timetable group memberships",
    "protocol": "openid-connect",
    "protocolMapper": "oidc-group-membership-mapper",
    "config": {
        "claim.name": "groups",
        "full.path": "true",
        "access.token.claim": "true",
        "id.token.claim": "false",
        "userinfo.token.claim": "false",
    },
}


class Keycloak:
    def __init__(self, url: str, username: str, password: str) -> None:
        self.url = url.rstrip("/")
        self.token = self.request(
            "/realms/master/protocol/openid-connect/token",
            "POST",
            {"grant_type": "password", "client_id": "admin-cli",
             "username": username, "password": password},
            form=True,
        )["access_token"]

    def request(self, path: str, method: str = "GET", body=None, *, form: bool = False):
        headers = {"Accept": "application/json"}
        if not form:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            headers["Content-Type"] = (
                "application/x-www-form-urlencoded" if form else "application/json"
            )
            data = (urlencode(body) if form else json.dumps(body)).encode()
        try:
            with urlopen(
                Request(self.url + path, data, headers, method=method), timeout=15,
            ) as response:
                content = response.read()
                return json.loads(content) if content.strip() else None
        except HTTPError as error:
            detail = error.read().decode(errors="replace")
            if not form:
                reason = ""
                try:
                    problem = json.loads(detail)
                    raw_reason = problem.get("errorMessage", problem.get("error", ""))
                    if isinstance(raw_reason, str) and raw_reason:
                        reason = f": {raw_reason}"
                except (ValueError, AttributeError):
                    pass
                raise RuntimeError(f"{method} {path} returned HTTP {error.code}{reason}") from None
            raise RuntimeError(f"Keycloak admin login returned HTTP {error.code}") from None

    def client(self, realm: str, name: str) -> dict | None:
        results = self.request(
            f"/admin/realms/{realm}/clients?" + urlencode({"clientId": name}),
        )
        return next((item for item in results if item["clientId"] == name), None)

    def group(self, realm: str, name: str, parent: dict | None = None) -> dict:
        path = f"/admin/realms/{realm}/groups"
        if parent is not None:
            path += f"/{parent['id']}/children"
        query = "?" + urlencode({"search": name, "exact": "true", "briefRepresentation": "false"})
        groups = self.request(path + query)
        existing = next((group for group in groups if group["name"] == name), None)
        if existing is None:
            self.request(path, "POST", {"name": name})
            groups = self.request(path + query)
            existing = next(group for group in groups if group["name"] == name)
        return existing

    def map_group_role(self, realm: str, group: dict, client: dict, role: str) -> None:
        prefix = f"/admin/realms/{realm}"
        role = self.request(f"{prefix}/clients/{client['id']}/roles/{role}")
        mapping = f"{prefix}/groups/{group['id']}/role-mappings/clients/{client['id']}"
        if not any(mapped["id"] == role["id"] for mapped in self.request(mapping)):
            self.request(mapping, "POST", [role])

    def mapper(self, realm: str, client: dict, desired: dict) -> None:
        path = f"/admin/realms/{realm}/clients/{client['id']}/protocol-mappers/models"
        existing = next(
            (mapper for mapper in self.request(path) if mapper["name"] == desired["name"]), None,
        )
        if existing is None:
            self.request(path, "POST", desired)
        elif any(existing.get(key) != value for key, value in desired.items()):
            self.request(f"{path}/{existing['id']}", "PUT", desired | {"id": existing["id"]})

    def authorization_rule(self, server: str, kind: str, specification: dict) -> None:
        path = f"{server}/{kind}"
        prefix = server + ("/permission" if kind.startswith("permission/") else "/policy")
        query = urlencode({"name": specification["name"]})
        existing = self.request(prefix + "?" + query)
        previous = next((item for item in existing if item["name"] == specification["name"]), None)
        if previous is None:
            self.request(path, "POST", specification)
        else:
            identifier = previous["id"]
            self.request(f"{path}/{identifier}", "PUT", specification | {"id": identifier})


def prepare_app_realm(keycloak: Keycloak, schools: list[str]) -> None:
    client = keycloak.client(APP_REALM, APP_CLIENT)
    if client is None:
        raise RuntimeError("The open-timetable realm and portal client must exist.")
    client_path = f"/admin/realms/{APP_REALM}/clients/{client['id']}"
    role_scope = f"{client_path}/scope-mappings/clients/{client['id']}"
    mapped_roles = {role["name"] for role in keycloak.request(role_scope)}
    roles = [keycloak.request(f"{client_path}/roles/{name}")
             for name in sorted(set(GROUP_ROLES.values()) - mapped_roles)]
    if roles:
        keycloak.request(role_scope, "POST", roles)
    if client["fullScopeAllowed"]:
        keycloak.request(client_path, "PUT", {"fullScopeAllowed": False})
    keycloak.mapper(APP_REALM, client, GROUP_MAPPER)
    groups = {}
    for name, role in GROUP_ROLES.items():
        groups[name] = keycloak.group(APP_REALM, name)
        keycloak.map_group_role(APP_REALM, groups[name], client, role)

    realm_path = f"/admin/realms/{APP_REALM}"
    if not keycloak.request(realm_path).get("adminPermissionsEnabled"):
        keycloak.request(realm_path, "PUT", {"adminPermissionsEnabled": True})
    management = keycloak.client(APP_REALM, "realm-management")
    permissions = keycloak.client(APP_REALM, "admin-permissions")
    if management is None or permissions is None:
        raise RuntimeError("Keycloak fine-grained admin permissions are unavailable.")
    for role in ("query-users", "query-groups"):
        keycloak.map_group_role(APP_REALM, groups["school-admins"], management, role)

    school_root = keycloak.group(APP_REALM, "schools")
    server = f"{realm_path}/clients/{permissions['id']}/authz/resource-server"
    school_admin_policy = "timetable-school-admin-role-group"
    keycloak.authorization_rule(server, "policy/group", {
        "name": school_admin_policy,
        "logic": "POSITIVE",
        "groups": [{"id": groups["school-admins"]["id"], "extendChildren": False}],
    })
    contract = Path(__file__).resolve().parents[2] / "front/config/keycloak_school_permissions.json"
    permissions_config = json.loads(contract.read_text())
    for code in schools:
        school = keycloak.group(APP_REALM, code, school_root)
        administrators = keycloak.group(APP_REALM, "school-admins", school)
        accounts = keycloak.group(APP_REALM, "accounts", school)
        school_policy = f"timetable-{code}-admin-membership"
        keycloak.authorization_rule(server, "policy/group", {
            "name": school_policy,
            "logic": "POSITIVE",
            "groups": [{"id": administrators["id"], "extendChildren": False}],
        })
        base = {
            "resourceType": "Groups",
            "policies": [school_admin_policy, school_policy],
            "decisionStrategy": "UNANIMOUS",
        }
        groups = {"school": school, "accounts": accounts, "school-admins": administrators}
        for permission in permissions_config:
            keycloak.authorization_rule(server, "permission/scope", base | {
                "name": f"timetable-{code}-{permission['suffix']}",
                "resources": [groups[permission["group"]]["id"]],
                "scopes": permission["scopes"],
            })



def prepare_master(keycloak: Keycloak, username: str, audience: str) -> tuple[str, str]:
    realm = "/admin/realms/master"
    client = keycloak.client("master", MASTER_CLIENT)
    if client is None:
        keycloak.request(f"{realm}/clients", "POST", {
            "clientId": MASTER_CLIENT,
            "name": "Symfony timetable administrator sign-in",
            "enabled": True,
            "protocol": "openid-connect",
            "publicClient": False,
            "clientAuthenticatorType": "client-secret",
            "secret": secrets.token_urlsafe(48),
            "directAccessGrantsEnabled": True,
            "standardFlowEnabled": False,
            "implicitFlowEnabled": False,
            "serviceAccountsEnabled": False,
            "fullScopeAllowed": False,
        })
        client = keycloak.client("master", MASTER_CLIENT)
    if client is None or client["publicClient"] or client["fullScopeAllowed"]:
        raise RuntimeError("Use a confidential master timetable client with restricted scope.")
    path = f"{realm}/clients/{client['id']}"
    roles = keycloak.request(f"{path}/roles")
    if not any(role["name"] == "ADMIN" for role in roles):
        keycloak.request(f"{path}/roles", "POST", {"name": "ADMIN"})
    role = keycloak.request(f"{path}/roles/ADMIN")
    role_scope = f"{path}/scope-mappings/clients/{client['id']}"
    if not any(mapped["id"] == role["id"] for mapped in keycloak.request(role_scope)):
        keycloak.request(role_scope, "POST", [role])
    keycloak.mapper("master", client, GROUP_MAPPER)
    keycloak.mapper("master", client, {
        "name": "Timetable API audience",
        "protocol": "openid-connect",
        "protocolMapper": "oidc-audience-mapper",
        "config": {"included.custom.audience": audience,
                   "access.token.claim": "true", "id.token.claim": "false"},
    })
    group = keycloak.group("master", "global-admins")
    keycloak.map_group_role("master", group, client, "ADMIN")
    admin_role = keycloak.request(f"{realm}/roles/admin")
    mapping = f"{realm}/groups/{group['id']}/role-mappings/realm"
    if not any(mapped["id"] == admin_role["id"] for mapped in keycloak.request(mapping)):
        keycloak.request(mapping, "POST", [admin_role])
    users = keycloak.request(f"{realm}/users?" + urlencode({"username": username, "exact": "true"}))
    if len(users) != 1:
        raise RuntimeError("The configured master administrator must already exist.")
    user = users[0]
    keycloak.request(f"{realm}/users/{user['id']}/groups/{group['id']}", "PUT")
    secret = keycloak.request(f"{path}/client-secret")["value"]
    return user["id"], secret


def prepare_provisioning(keycloak: Keycloak) -> str:
    realm = f"/admin/realms/{APP_REALM}"
    client = keycloak.client(APP_REALM, PROVISIONING_CLIENT)
    if client is None:
        keycloak.request(f"{realm}/clients", "POST", {
            "clientId": PROVISIONING_CLIENT,
            "name": "Symfony timetable account synchronization",
            "enabled": True,
            "protocol": "openid-connect",
            "publicClient": False,
            "clientAuthenticatorType": "client-secret",
            "secret": secrets.token_urlsafe(48),
            "directAccessGrantsEnabled": False,
            "standardFlowEnabled": False,
            "implicitFlowEnabled": False,
            "serviceAccountsEnabled": True,
            "fullScopeAllowed": False,
        })
        client = keycloak.client(APP_REALM, PROVISIONING_CLIENT)
    if (
        client is None or client["publicClient"] or client["fullScopeAllowed"]
        or client["directAccessGrantsEnabled"] or client["standardFlowEnabled"]
        or not client["serviceAccountsEnabled"]
    ):
        raise RuntimeError("The provisioning client must be restricted to service accounts.")
    path = f"{realm}/clients/{client['id']}"
    scope = next(
        (scope for scope in keycloak.request(f"{realm}/client-scopes")
         if scope["name"] == "kc-admin-api"),
        None,
    )
    if scope is None:
        raise RuntimeError("The kc-admin-api client scope is missing from the timetable realm.")
    keycloak.request(f"{path}/default-client-scopes/{scope['id']}", "PUT")
    management = keycloak.client(APP_REALM, "realm-management")
    service = keycloak.request(f"{path}/service-account-user")
    role = keycloak.request(f"{realm}/clients/{management['id']}/roles/manage-users")
    mappings = [
        f"{realm}/users/{service['id']}/role-mappings/clients/{management['id']}",
        f"{path}/scope-mappings/clients/{management['id']}",
    ]
    for mapping in mappings:
        assigned = keycloak.request(mapping)
        if not any(item["id"] == role["id"] for item in assigned):
            keycloak.request(mapping, "POST", [role])
        obsolete = [item for item in assigned if item["name"] in {"query-users", "query-groups"}]
        if obsolete:
            keycloak.request(mapping, "DELETE", obsolete)

    return keycloak.request(f"{path}/client-secret")["value"]


def dotenv(path: Path) -> dict[str, str]:
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            key, separator, value = line.partition("=")
            if separator and not key.startswith("#"):
                values[key] = value.strip().strip('"').strip("'")
    return values


def update_env(path: Path, values: dict[str, str]) -> None:
    lines = path.read_text().splitlines() if path.exists() else []
    additions = values.copy()
    for index, line in enumerate(lines):
        key = line.partition("=")[0]
        if key in additions:
            lines[index] = f"{key}={additions.pop(key)}"
    lines.extend(f"{key}={value}" for key, value in additions.items())
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        temporary.write("\n".join(lines) + "\n")
    os.replace(temporary.name, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8082")
    parser.add_argument("--school", action="append", default=[], help="Scheduling school code")
    directory = Path(__file__).resolve().parent
    parser.add_argument("--credentials", type=Path, default=directory / ".env.keycloak")
    parser.add_argument(
        "--portal-env", type=Path, default=directory.parents[1] / "front/.env.local",
    )
    args = parser.parse_args()
    credentials = dotenv(args.credentials)
    portal = dotenv(args.portal_env)
    username = credentials.get("KEYCLOAK_ADMIN_USERNAME", "keycloak-admin")
    keycloak = Keycloak(args.url, username, credentials["KEYCLOAK_ADMIN_PASSWORD"])
    prepare_app_realm(keycloak, args.school)
    subject, secret = prepare_master(
        keycloak, username, portal.get("KEYCLOAK_API_AUDIENCE", "timetable-api"),
    )
    provisioning_secret = prepare_provisioning(keycloak)
    update_env(args.portal_env, {
        "KEYCLOAK_MASTER_ISSUER": f"{keycloak.url}/realms/master",
        "KEYCLOAK_MASTER_CLIENT_ID": MASTER_CLIENT,
        "KEYCLOAK_MASTER_CLIENT_SECRET": secret,
        "KEYCLOAK_PROVISIONING_CLIENT_ID": PROVISIONING_CLIENT,
        "KEYCLOAK_PROVISIONING_CLIENT_SECRET": provisioning_secret,
    })
    print(f"Configured Keycloak authorization groups for {APP_REALM} and master.")
    print(f"Master timetable administrator: {username} (Keycloak user ID {subject})")


if __name__ == "__main__":
    main()
