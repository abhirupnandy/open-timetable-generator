import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.timetable_config import load_timetable_config
from app.db.models import AcademicGroup, Room, School, Student, StudentGroupMembership, TimetableRun

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "bennett-sem2-2026-27"


@pytest.mark.skipif(
    not shutil.which("php") or not (ROOT / "front/vendor/autoload.php").is_file(),
    reason="The Symfony dependencies must be installed",
)
def test_symfony_processes_a_postgresql_solver_job(postgres_schema, tmp_path):
    from tests.conftest import upgrade_schema

    with postgres_schema() as (database_url, engine):
        upgrade_schema(database_url)
        config = load_timetable_config(SAMPLE / "pdf-hybrid-trial/pdf-timetable-config.toml")
        snapshot = tmp_path / "settings.json"
        snapshot.write_text(config.model_dump_json(), encoding="utf-8")
        (tmp_path / "sitecustomize.py").write_text(
            "import sys\n"
            "class NoDjango:\n"
            "    def find_spec(self, fullname, path=None, target=None):\n"
            "        if fullname == 'django' or fullname.startswith('django.'):\n"
            "            raise ImportError('Django must not load in the standalone solver')\n"
            "sys.meta_path.insert(0, NoDjango())\n",
            encoding="utf-8",
        )
        url = make_url(database_url)
        php_env = {
            **os.environ,
            "DATABASE_URL": url.set(drivername="postgresql").difference_update_query(
                ["options"]
            ).render_as_string(hide_password=False),
            "PGOPTIONS": url.query["options"],
            "TIMETABLE_OUTPUT_DIR": str(tmp_path),
            "TIMETABLE_PYTHON": sys.executable,
            "PYTHONPATH": str(tmp_path),
        }

        def console(*args, check=True):
            return subprocess.run(
                ["php", "bin/console", *args],
                cwd=ROOT / "front",
                env=php_env,
                text=True,
                capture_output=True,
                check=check,
                timeout=90,
            )

        imported = subprocess.run(
            ["php", "-r", r"""
                use Symfony\Component\Security\Core\Authorization\AuthorizationCheckerInterface;

                require 'vendor/autoload.php';
                $parser = new Doctrine\DBAL\Tools\DsnParser(['postgresql' => 'pdo_pgsql']);
                $params = $parser->parse(getenv('DATABASE_URL'));
                $db = Doctrine\DBAL\DriverManager::getConnection($params);
                $authorization = new class implements AuthorizationCheckerInterface {
                    public function isGranted(mixed $attribute, mixed $subject = null): bool {
                        return $attribute === App\Security\PortalVoter::GLOBAL_ADMIN;
                    }
                };
                $format = new App\Timetable\WorkbookFormat(getcwd());
                $data = new App\Timetable\WorkbookData($db, $format, $authorization);
                $seeder = new App\Timetable\WorkbookSeeder($data, getcwd());
                $options = [
                    'prefix' => 'CUTOVER', 'schools' => 1, 'groups_per_school' => 1,
                    'subjects_per_school' => 4, 'students_per_group' => 0,
                ];
                $configured = [];
                $seed = $seeder->seed($options, static function (array $codes) use (&$configured) {
                    $configured = $codes;
                    return static function (): void {
                        throw new RuntimeException('Unexpected Keycloak rollback.');
                    };
                });
                if (!$seed['ok'] || $seed['counts']['Groups'] !== 2
                    || $seed['counts']['KeycloakSchools'] !== 1
                    || $configured !== ['CUTOVER-S01']) {
                    fwrite(STDERR, json_encode($seed));
                    exit(3);
                }
                try {
                    $seeder->seed(['prefix' => 'ROLLBACK'] + $options, static function (): never {
                        throw new RuntimeException('Keycloak unavailable');
                    });
                    exit(5);
                } catch (RuntimeException $error) {
                    $saved = $db->fetchOne(
                        'SELECT id FROM schools WHERE code = ?', ['ROLLBACK-S01'],
                    );
                    if ($error->getMessage() !== 'Keycloak unavailable' || $saved) {
                        throw $error;
                    }
                }
                $roster = new App\Timetable\StudentRoster($format, $db, $authorization);
                $rosterPath = dirname($argv[2]).'/roster.xlsx';
                ob_start();
                $rows = ['Students' => [['enrollment_number' => '001', 'name' => 'Student']]];
                $format->download($rows, 'student_roster.xlsx', 'workbook_roster')->sendContent();
                file_put_contents($rosterPath, ob_get_clean());
                $groupId = (int) $db->fetchOne(
                    'SELECT id FROM academic_groups WHERE group_type = ?', ['BATCH'],
                );
                $rosterResult = $roster->import($rosterPath, 'example.test', $groupId, [], true);
                $email = $db->fetchOne('SELECT email FROM students');
                if (!$rosterResult['ok'] || $email !== '001@example.test') {
                    fwrite(STDERR, json_encode($rosterResult));
                    exit(4);
                }
                $result = $data->import($argv[1]);
                if (!$result['ok']) {
                    fwrite(STDERR, json_encode($result));
                    exit(1);
                }
                ob_start();
                $data->download('export')->sendContent();
                file_put_contents($argv[2], ob_get_clean());
                $roundTrip = $data->import($argv[2]);
                if ($roundTrip !== $result) {
                    fwrite(STDERR, json_encode($roundTrip));
                    exit(2);
                }
            """, str(SAMPLE / "soai_sem2_sample.xlsx"), str(tmp_path / "round-trip.xlsx")],
            cwd=ROOT / "front",
            env=php_env,
            text=True,
            capture_output=True,
            timeout=60,
        )
        assert imported.returncode == 0, imported.stderr

        queued = console("app:timetable:enqueue", str(snapshot), check=False)
        assert queued.returncode == 0, queued.stderr
        run_id = queued.stdout.strip()
        duplicate = console("app:timetable:enqueue", str(snapshot), check=False)
        assert duplicate.returncode != 0
        assert "already in progress" in duplicate.stderr
        console("app:timetable:work", "--once")
        edited = subprocess.run(
            ["php", "-r", r"""
                use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
                use Symfony\Component\Security\Core\Authorization\AuthorizationCheckerInterface;
                use Symfony\Component\Security\Core\Authentication\Token\Storage\TokenStorage;
                use Symfony\Component\Security\Http\Authenticator\Token\PostAuthenticationToken;

                require 'vendor/autoload.php';
                $url = getenv('DATABASE_URL');
                $parser = new Doctrine\DBAL\Tools\DsnParser(['postgresql' => 'pdo_pgsql']);
                $db = Doctrine\DBAL\DriverManager::getConnection($parser->parse($url));
                $permissions = new class implements AuthorizationCheckerInterface {
                    public function isGranted(mixed $attribute, mixed $subject = null): bool {
                        return true;
                    }
                };
                $tokens = new TokenStorage();
                $admin = new App\Security\Account(1, 'global', '', 'ADMIN', null, null);
                $tokens->setToken(new PostAuthenticationToken($admin, 'main', $admin->getRoles()));
                $fs = new Symfony\Component\Filesystem\Filesystem();
                $root = dirname(getcwd());
                $output = getenv('TIMETABLE_OUTPUT_DIR');
                $python = getenv('TIMETABLE_PYTHON');
                $files = new App\Timetable\RunFiles(
                    $db, $fs, $permissions, new Psr\Log\NullLogger(), $root, $output,
                );
                $catalog = new App\Timetable\RunCatalog($db, $tokens, $url);
                $records = new App\Timetable\SchoolRecords($db, $tokens, $url);
                $settings = new App\Timetable\SettingsStore($fs, $root);
                $editor = new App\Timetable\RunEditor(
                    $db, $catalog, $files, $records, $settings, $fs, $permissions,
                    $root, $python, $url,
                );
                $run = $catalog->read('/timetable/runs/'.$argv[1], []);
                $entry = $run['result']['entries'][0];
                $draft = $editor->move($argv[1], [[
                    'session_id' => $entry['session_id'], 'day' => $entry['day'],
                    'start_period' => $entry['start_period'], 'room' => $entry['room'],
                ]]);
                if ($draft['status'] !== 'succeeded' || $draft['source_run_id'] !== $argv[1]) {
                    fwrite(STDERR, json_encode($draft['result']['validation']));
                    exit(1);
                }
                $xlsx = new App\Timetable\RunWorkbook($catalog, new App\Timetable\PrintLayout());
                ob_start();
                $xlsx->download($draft['id'], 'grid_by_faculty.xlsx')->sendContent();
                file_put_contents($output.'/run-grid.xlsx', ob_get_clean());
                $queue = new App\Timetable\RunQueue(
                    $db, $fs, $root, $output, $python, $url, $editor,
                );
                $pending = $queue->enqueue(json_decode(file_get_contents($argv[2]), true));
                try {
                    $files->delete([$draft['id'], $pending]);
                    exit(2);
                } catch (ConflictHttpException) {
                    if (!is_dir($files->path($draft['id']))) {
                        exit(3);
                    }
                }
                $queue->cancelIfOwned($pending);
                $queue->workOne();
                $deleted = $files->delete([$draft['id'], $pending]);
                if ($deleted !== ['deleted' => 2, 'cleanup_pending' => false]
                    || file_exists($files->path($draft['id']))
                    || file_exists($files->path($pending))
                    || !file_exists($files->path($argv[1]))) {
                    exit(4);
                }
            """, run_id, str(snapshot)],
            cwd=ROOT / "front",
            env=php_env,
            text=True,
            capture_output=True,
            timeout=100,
        )
        assert edited.returncode == 0, edited.stderr
        assert (tmp_path / "run-grid.xlsx").read_bytes().startswith(b"PK")
        assert (tmp_path / "runs" / run_id / "timetable_master.csv").is_file()

        with Session(engine) as session:
            run = session.scalar(select(TimetableRun).where(TimetableRun.id == run_id))
            assert run is not None
            assert run.status == "succeeded", (run.error_detail, run.log)
            assert run.executor == "symfony"
            assert run.session_count == 211
            assert run.result_json["validation"] == {
                "is_valid": True,
                "conflicts": 0,
                "violations": [],
            }
            school = session.scalar(select(School).where(School.code == "SOAI"))
            group = session.scalar(
                select(AcademicGroup).where(AcademicGroup.code == "BTECH-Y1-G2-B4")
            )
            school_id = school.id
            group_id = group.id
            student = Student(enrollment_number="STUDENT-TEST")
            session.add(student)
            session.flush()
            session.add(StudentGroupMembership(academic_group_id=group.id, student_id=student.id))
            recorded = run.result_json
            foreign_entry = {
                **recorded["entries"][0],
                "session_id": "assignment:other:session:1",
                "school_code": "OTHER",
                "school": "Other",
                "room": "PCB204",
                "group_code": "BCA-Y1-A",
                "subject": "Other school lesson",
            }
            run.result_json = {**recorded, "entries": [*recorded["entries"], foreign_entry]}
            session.commit()
        envelope = json.loads((tmp_path / "runs" / run_id / "solver-result.json").read_text())
        assert envelope["version"] == 1
        assert envelope["status"] == "succeeded"
        cancelled_id = console("app:timetable:enqueue", str(snapshot)).stdout.strip()
        scoped = subprocess.run(
            [
                "php", "-r", r"""
                    use App\Security\Account;
                    use Symfony\Component\Security\Core\Authentication\Token\Storage\TokenStorage;
                    use Symfony\Component\Security\Http\Authenticator\Token\PostAuthenticationToken;

                    require 'vendor/autoload.php';
                    $url = getenv('DATABASE_URL');
                    $parser = new Doctrine\DBAL\Tools\DsnParser(['postgresql' => 'pdo_pgsql']);
                    $db = Doctrine\DBAL\DriverManager::getConnection($parser->parse($url));
                    $queue = new App\Timetable\RunQueue(
                        $db, new Symfony\Component\Filesystem\Filesystem(),
                        dirname(getcwd()), getenv('TIMETABLE_OUTPUT_DIR'),
                        getenv('TIMETABLE_PYTHON'), $url
                    );
                    if (!$queue->publishIfOwned($argv[1], true)
                        || !$queue->cancelIfOwned($argv[3])) {
                        exit(2);
                    }
                    $tokens = new TokenStorage();
                    $catalog = new App\Timetable\RunCatalog($db, $tokens, $url);
                    $records = new App\Timetable\SchoolRecords($db, $tokens, $url);
                    $accounts = [
                        new Account(1, 'global', '', 'ADMIN', null, null),
                        new Account(2, 'school', '', 'ADMIN', (int) $argv[2], 'SOAI'),
                        new Account(3, 'faculty', '', 'FACULTY', (int) $argv[2], 'SOAI',
                            canViewSchoolTimetables: true, facultyCode: 'AN'),
                        new Account(4, 'student', '', 'STUDENT', null, null,
                            studentEnrollment: 'STUDENT-TEST'),
                    ];
                    $views = [];
                    foreach ($accounts as $account) {
                        $tokens->setToken(
                            new PostAuthenticationToken($account, 'main', $account->getRoles())
                        );
                        $views[] = $catalog->read('/timetable/runs/'.$argv[1], []);
                    }
                    $school = $accounts[1];
                    $tokens->setToken(
                        new PostAuthenticationToken($school, 'main', $school->getRoles())
                    );
                    ob_start();
                    $catalog->csv('/timetable/runs/'.$argv[1].'/files/timetable_master.csv')
                        ->sendContent();
                    $csv = ob_get_clean();
                    $availability = $catalog->read('/rooms/availability', ['run_id' => $argv[1]]);
                    $twig = new Twig\Environment(new Twig\Loader\FilesystemLoader('templates'), [
                        'autoescape' => 'html', 'strict_variables' => true,
                    ]);
                    $printer = new App\Timetable\TimetablePdf(
                        $catalog, new App\Timetable\PrintLayout(), $twig
                    );
                    $pdf = $printer->download($argv[1], ['by' => 'group', 'entity' => 'BCA-Y1-A']);
                    $out = getenv('TIMETABLE_OUTPUT_DIR');
                    file_put_contents($out.'/group.pdf', $pdf->getContent());
                    $tokens->setToken(
                        new PostAuthenticationToken($accounts[2], 'main', $accounts[2]->getRoles())
                    );
                    try {
                        $printer->download($argv[1], [
                            'by' => 'faculty', 'scope' => 'school-faculty', 'entity' => 'OUTSIDE',
                        ]);
                        exit(4);
                    } catch (Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException) {
                    }
                    $tokens->setToken(
                        new PostAuthenticationToken($accounts[3], 'main', $accounts[3]->getRoles())
                    );
                    $pdf = $printer->download($argv[1], ['by' => 'group']);
                    file_put_contents($out.'/student.pdf', $pdf->getContent());
                    $tokens->setToken(
                        new PostAuthenticationToken($school, 'main', $school->getRoles())
                    );
                    echo json_encode(
                        [$views, $availability, $csv, $records->read('/groups', []),
                         count($records->read('/assignments', []))],
                        JSON_THROW_ON_ERROR
                    );
                """, run_id, str(school_id), cancelled_id,
            ],
            cwd=ROOT / "front",
            env=php_env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert scoped.returncode == 0, scoped.stderr
        views, availability, csv, groups, assignment_count = json.loads(scoped.stdout)
        global_view, school_view, faculty_view, student_view = views
        assert len(global_view["result"]["entries"]) == 212
        assert len(school_view["result"]["entries"]) == 211
        assert "score_report" not in school_view["result"]
        assert {entry["faculty_code"] for entry in faculty_view["result"]["entries"]} == {"AN"}
        assert student_view["session_count"] is None
        student_entries = student_view["result"]["entries"]
        assert {"BTECH-Y1-G2", "BTECH-Y1-G2-B4", "BTECH-Y1-ENV-JOINT"} <= {
            entry["group_code"] for entry in student_entries
        }
        assert {entry["school_code"] for entry in student_entries} == {"SOAI"}
        assert sum(booking["subject"] is None for room in availability["rooms"]
                   for booking in room["occupied"]) == 1
        assert len(csv.splitlines()) == 212
        assert ",Other" not in csv
        assert (tmp_path / "group.pdf").read_bytes().startswith(b"%PDF")
        assert (tmp_path / "student.pdf").read_bytes().startswith(b"%PDF")
        if shutil.which("pdftotext"):
            group_text = subprocess.check_output(
                ["pdftotext", "-layout", str(tmp_path / "group.pdf"), "-"], text=True,
            )
            pages = [page for page in group_text.split("\f") if page.strip()]
            assert len(pages) > 1
            assert all("Timetable: BCA-Y1-A" in page and "08:20" in page for page in pages)
            assert all(f"Run {run_id}" in page for page in pages)
            assert "Other school lesson" not in group_text
            student_text = subprocess.check_output(
                ["pdftotext", "-layout", str(tmp_path / "student.pdf"), "-"], text=True,
            )
            assert "BTECH-Y1-G2-B4" in student_text
            assert "BCA-Y1-A" not in student_text
        assert len(groups) == 29
        assert assignment_count == 157
        assert {row["course_name"] for row in groups} >= {"B.Tech AI", "M.Tech AI"}
        console("app:timetable:work", "--once")
        with Session(engine) as session:
            cancelled = session.get(TimetableRun, cancelled_id)
            assert cancelled.status == "failed"
            assert "cancelled" in cancelled.error_summary
        assert not (tmp_path / "runs" / cancelled_id / "input_snapshot.json").exists()
        cleanup = subprocess.run(
            [
                "php", "-r", r"""
                    use Symfony\Component\Security\Core\Authentication\Token\Storage\TokenStorage;
                    use Symfony\Component\Security\Http\Authenticator\Token\PostAuthenticationToken;

                    require 'vendor/autoload.php';
                    $url = getenv('DATABASE_URL');
                    $parser = new Doctrine\DBAL\Tools\DsnParser(['postgresql' => 'pdo_pgsql']);
                    $db = Doctrine\DBAL\DriverManager::getConnection($parser->parse($url));
                    $tokens = new TokenStorage();
                    $superuser = new App\Security\Account(1, 'global', '', 'ADMIN', null, null);
                    $tokens->setToken(
                        new PostAuthenticationToken($superuser, 'main', $superuser->getRoles())
                    );
                    $cleanup = new App\Timetable\RecordCleanup($db, $tokens, $url);
                    echo json_encode([
                        $cleanup->clear([
                            'mode' => 'batches', 'ids' => [(int) $argv[1]], 'confirm' => true,
                        ]),
                        $cleanup->clear([
                            'mode' => 'schools', 'ids' => [(int) $argv[2]], 'confirm' => true,
                        ]),
                    ], JSON_THROW_ON_ERROR);
                """, str(group_id), str(school_id),
            ],
            cwd=ROOT / "front",
            env=php_env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert cleanup.returncode == 0, cleanup.stderr
        batch_report, school_report = json.loads(cleanup.stdout)
        assert batch_report["removed"]["groups"] == 1
        assert school_report["removed"]["schools"] == 1
        assert school_report["rooms_retained"] == 19
        with Session(engine) as session:
            assert len(session.scalars(select(Room).where(Room.school_id.is_(None))).all()) == 19
