# Keycloak for the Symfony portal

The local Symfony deployment can render the username and password form on its own sign-in page. With `KEYCLOAK_PASSWORD_FORM=1`, Symfony verifies credentials with Keycloak through a confidential server-side request and keeps the returned tokens in its server-side session. The browser stays on Symfony for sign-in and logout. Keycloak stores credentials in its own PostgreSQL database. The timetable database stores account links and scheduling data.

Symfony uses the signed Keycloak group path and client role together with the linked timetable profile. Global administrators use the `master` realm. The `open-timetable` realm serves school administrators, coordinators, faculty, and students. A school administrator also needs the matching `/schools/<school-code>/school-admins` group. Account management in the Keycloak console is delegated within that school.

## Local setup

Follow the root setup guide to start Portainer, Keycloak, and both PostgreSQL containers. The project’s startup script prepares `deploy/keycloak/.env.keycloak` and `front/.env.local` on a fresh checkout. Keep both files private. Keycloak imports the `open-timetable` realm from this directory when it first starts. [Ubuntu and Fedora local setup](../../README.md#local-setup-on-ubuntu-and-fedora)

In the [master administration console](http://127.0.0.1:8082/admin/master/console/), use the master administrator credentials in the private file. Run the provisioning command from the repository root to configure the timetable clients, roles, and authorization groups. Pass a `--school` argument for each existing school that needs delegated Keycloak account management.

```bash
python3 deploy/keycloak/provision_groups.py --school SOAI
```

This command uses the master administrator from `deploy/keycloak/.env.keycloak`. It writes the confidential client configuration to `front/.env.local` and prints the master administrator’s immutable user ID. On a fresh timetable database, use the printed username and user ID to link the administrator in Symfony. [Link the global administrator](../../README.md#6-install-symfony-dependencies-and-link-the-global-administrator)

The master administrator can sign in at the same Symfony form as the school accounts. The local Symfony login uses Keycloak’s Direct Access Grants. Keycloak’s admin-console browser flow stays separate. Additional school codes can be configured with another `--school` argument.

The Symfony **Sample data seeder** configures the new schools' Keycloak groups and permissions during the seed. The seed form uses the current master administrator password for that request. For existing school codes, use the provisioning command with the corresponding `--school` options.

In Symfony, open **Accounts → Create account** or **Import accounts**. Give each new account a username and initial password. Faculty and student names and email addresses can come from existing scheduling records. Other school accounts need a name and email address. Global administrators must enter their own master password to create global or school administrator accounts. School administrators can create coordinators, faculty, and students for their school. New account passwords go directly to Keycloak.

Open [Symfony sign-in](http://127.0.0.1:8080/login). The password form uses Keycloak Direct Access Grants, which require users to finish temporary-password changes and other required actions through Keycloak before signing in. A linked account's password changes are handled through the Keycloak account console.

For a public deployment, use the standard browser flow by leaving `KEYCLOAK_PASSWORD_FORM=0` and disabling Direct Access Grants on the portal client. Run Keycloak in production mode behind HTTPS and update its hostname, issuer, and the client's exact sign-in and post-logout redirect URLs. The browser flow uses Authorization Code with PKCE and supports Keycloak's interactive authentication and enrollment steps. The bundled Compose file is for loopback development. The dedicated PostgreSQL volume persists Keycloak accounts and configuration.
