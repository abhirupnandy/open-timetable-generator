# Symfony timetable portal

This is the Symfony frontend for Open Timetable Generator. Twig renders the pages, Tailwind styles them, and local JavaScript handles interactions. EasyAdmin registers the portal routes. It uses the Django API for account data, scheduling records, solver runs and exports. Sign in with the same accounts you use with Django. Symfony stores the Django session token server-side and refreshes the account profile on authenticated requests.

The [migration plan](../MIGRATE.md) describes the cutover to Symfony with an on-demand Python solver.

## Run locally

You need PHP 8.4 or later, Composer, Node.js 22 or later, npm, and the Django backend. From the repository root, configure PostgreSQL as described in the [project setup](../README.md#setup), then apply the schema and start Django.

```bash
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked --env-file .env python manage.py runserver 127.0.0.1:8001
```

If this is a fresh database, create the first global administrator from the repository root.

```bash
uv run --locked python manage.py create_account
```

In another terminal, install and run the Symfony frontend.

```bash
cd front
composer install
npm ci
npm run build
php -r 'umask(0077); file_put_contents(".env.local", "APP_SECRET=".bin2hex(random_bytes(32)).PHP_EOL, FILE_APPEND);'
php -d variables_order=EGPCS -d upload_max_filesize=20M -d post_max_size=22M -S 127.0.0.1:8080 -t public
```

Generate `APP_SECRET` once per installation and keep it in `front/.env.local` or the process environment. Open <http://127.0.0.1:8080/>. Django defaults to port 8001. For another address, set `TIMETABLE_API_URL` in `front/.env.local` to the upstream base URL without `/api/v1`. Use `APP_ENV=prod` when deploying the portal.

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

**Accounts** has separate tabs for global admins, school admins, coordinators, faculty and students. Global admins can open every tab and create or edit accounts. School admins can browse their own school's school admins, coordinators, faculty and students. Coordinators can browse their own school's faculty and students. The directory links student accounts to schools through active group memberships. Faculty and students can change their own passwords after signing in.

Search, sort, or filter accounts by status in any tab. Global admins can also filter the Coordinators, Faculty, and Students tabs by school. School admins and coordinators require a school when you create their accounts. To create student accounts, first import a scheduling workbook with a populated `StudentMemberships` sheet or import the roster through the existing roster workflow.

Symfony voters authorize the portal pages and control which links appear in the sidebar. Django enforces school and personal timetable scopes on the data and downloads. The separate Next.js app under `frontend/` provides individual record editing and the dedicated roster upload form.

**Notifications** report sign-in, changes to accounts and settings, workbook validation, and timetable actions. Error toasts stay visible until dismissed, and form validation details stay on the page.

## Imports

Global admins can open **Imports** to download a blank template or sample workbook, export current scheduling records, and upload a replacement workbook. The workspace shows current record totals, successful import counts, and validation issues by sheet, row, and field.

The **Sample data seeder** tab adds fictional scheduling records alongside existing data. Set a new dataset prefix, school and group counts, subjects, students, and weekly sessions. The generator uses every room type and adds groups with lab batches. Choose four or more subjects per school for the full mix of subject types, delivery modes, faculty designations, and time preferences. Symfony renders the form and Django validates the inputs and writes the generated records through the workbook importer.

## School records

Use **Add** or **Edit** to open a record form. Global admins manage schools, rooms, and shared subjects. School admins and coordinators can create and edit their school's courses, groups, faculty, school-owned subjects, and teaching assignments.

In **Rooms**, global admins can delete any room and school admins can delete rooms their school owns. Deletion requires confirmation and removes the room's unavailability entries. Release room allocations and session locks before deleting.

Use the selection boxes in any School Records table to delete several records together. The header checkbox selects eligible rows on the current page. **Delete selected** lists the records for confirmation, and Django validates the entire selection before deleting it in one transaction.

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
