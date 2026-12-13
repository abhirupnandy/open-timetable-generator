# Symfony timetable portal

Symfony serves the portal and the scheduling API. Keycloak manages login and issues JWTs. Symfony validates those JWTs and looks up school and timetable access from the application database.

## Run locally

Set up the timetable database and Keycloak first. Create a dedicated `front/.env.local` with an installation-specific `APP_SECRET`, the timetable `DATABASE_URL`, and the Keycloak issuer, confidential client secret, client ID, and API audience. Start with the Symfony-hosted login form enabled. [Project setup](../README.md#run-locally) [Keycloak setup](../deploy/keycloak/README.md)

In the portal directory, install dependencies and start the web process.

```bash
cd front
composer install
npm ci
npm run build
php -d variables_order=EGPCS -d upload_max_filesize=20M -d post_max_size=22M -S 127.0.0.1:8080 -t public
```

From `front/` in another terminal, start the queue worker.

```bash
php bin/console app:timetable:work
```

Open <http://127.0.0.1:8080/>. The worker defaults to the repository's `.venv/bin/python`. Set `TIMETABLE_PYTHON` or `TIMETABLE_OUTPUT_DIR` in `front/.env.local` if the deployment uses different paths.

## Timetable workspace

Open **Timetable** in the portal sidebar. Its shortcuts open the published schedule, generation, and run history according to your role.

- **Published** shows the current schedule as a week grid or an agenda with a PDF option. Staff can filter by group, faculty member, or room. Global administrators can also filter by school. Select a session or drag it to another slot in the week grid to open the move dialog and save a new draft.
- **Room availability** shows scheduled bookings for the selected run, day, and period. Bookings outside your school show as occupied.
- **Generate** starts the solver and links to live progress.
- **Run history** filters past runs. Open a run to view its schedule, select a session to move it, or download exports. Global administrators can publish a draft and view its score report.
- **Constraints** exposes the calendar, solver, hard, flexible, soft, and joint-group settings. The calendar uses a teaching-week grid with period times and blocked slots. Joint groups use an editable table of assignment groups and attending groups. Staff can read these settings and global administrators can save changes or restore defaults.

Students see only **My timetable** in the sidebar. Faculty see **My timetable** and **School timetables**, where they can filter published schedules by faculty member. Coordinators see Published, Room availability, Run history and read-only Constraints tabs. Global administrators also see Generate and can manage constraints.

## Accounts and permissions

| Role | Access |
| --- | --- |
| Global administrator | Create and edit accounts, import and export workbooks, generate and publish runs, and view institution-wide records and timetables |
| School administrator or coordinator | Browse their school's records, view run history, move their school’s sessions in a new draft, and access their school’s timetables and exports |
| Faculty | View and print their own published timetable and those of active colleagues teaching their school’s courses. Link the account to an active faculty record |
| Student | View and print their own published timetable, including applicable parent-group and joint classes. Link the account to an enrollment number from an imported roster |

**Accounts** has separate tabs for global admins, school admins, coordinators, faculty and students. Global admins can open every tab and create, import, or edit accounts. Creating or importing accounts in Symfony creates the same credentials in Keycloak and assigns the appropriate groups. Global and school administrator creation requires the current master administrator’s password. School admins can browse their own school's school admins, coordinators, faculty and students. Coordinators can browse their own school's faculty and students. The directory links student accounts to schools through active group memberships. Users can manage their password in Keycloak through the portal’s password link.

Search, sort, or filter accounts by status in any tab. Global admins can also filter the Coordinators, Faculty, and Students tabs by school. School admins and coordinators require a school when you create their accounts. Use **Accounts → Import accounts** for explicit login accounts. Scheduling workbook imports and student roster uploads only update scheduling records. A roster can provide a student’s existing name, email, and school when you create that student’s account.

Symfony voters authorize the portal pages and control which links appear in the sidebar. Symfony also enforces school and personal timetable scopes on records and downloads.

**Notifications** report sign-in, changes to accounts and settings, workbook validation, and timetable actions. Error toasts stay visible until dismissed, and form validation details stay on the page.

## Imports

Global admins can open **Imports** to download a blank template or sample workbook, export current scheduling records, and upload a replacement workbook. The workspace shows current record totals, successful import counts, and validation issues by sheet, row, and field.

The **Sample data seeder** tab adds fictional scheduling records alongside existing data. Set a new dataset prefix, school and group counts, subjects, students, and weekly sessions. The generator uses every room type and adds groups with lab batches. Choose four or more subjects per school for the full mix of subject types, delivery modes, faculty designations, and time preferences. Symfony validates the rows and configures a Keycloak group and delegated permissions for each seeded school before committing the workbook data. Enter your current Keycloak administrator password to run the seeder. Faculty and student logins can be added separately from **Accounts**.

## School records

Use **Add** or **Edit** to open a record form. Global admins manage schools, rooms, and shared subjects. School admins and coordinators can create and edit their school's courses, groups, faculty, school-owned subjects, and teaching assignments.

In **Rooms**, global admins can delete any room and school admins can delete rooms their school owns. Deletion requires confirmation and removes the room's unavailability entries. Release room allocations and session locks before deleting.

Use the selection boxes in any School Records table to delete several records together. The header checkbox selects eligible rows on the current page. **Delete selected** lists the records for confirmation, and Symfony validates the entire selection before deleting it in one transaction.

Global admins can open **Cleanup** from School Records and confirm deletion of selected batches, selected schools, or all scheduling data. School deletion also removes scoped login accounts and dependent records. The original rooms stay in inventory with their school assignment cleared. Clearing all scheduling data unpublishes the current timetable and retains run history.

## Frontend styles

Tailwind scans the Twig templates and portal scripts and generates `public/portal.css` from `assets/styles/portal.css`. Use `npm run watch` during development. Run `npm ci` and `npm run build` when packaging the frontend for deployment. The generated file is served directly by Symfony’s web server.

Portal utilities use the `tw:` prefix. The portal loads the compiled CSS and local JavaScript for navigation, forms and notifications.

## Checks

```bash
composer validate --strict
npm run build
php bin/console lint:container
php bin/console lint:twig templates
```
