<?php

namespace App\Timetable;

use App\Security\PortalVoter;
use Doctrine\DBAL\Connection;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\Filesystem\Filesystem;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;
use Symfony\Component\HttpKernel\Exception\ServiceUnavailableHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Process\Process;
use Symfony\Component\Security\Core\Authorization\AuthorizationCheckerInterface;

final readonly class RunEditor
{
    public function __construct(
        private Connection $db,
        private RunCatalog $catalog,
        private RunFiles $files,
        private SchoolRecords $records,
        private SettingsStore $settings,
        private Filesystem $filesystem,
        private AuthorizationCheckerInterface $authorization,
        #[Autowire('%kernel.project_dir%/..')] private string $root,
        #[Autowire('%env(TIMETABLE_PYTHON)%')] private string $python,
        #[Autowire('%env(DATABASE_URL)%')] private string $databaseUrl,
    ) {
    }

    public function move(string $id, array $edits): array
    {
        if (!$this->authorization->isGranted(PortalVoter::STAFF)) {
            throw new AccessDeniedHttpException();
        }
        if (!$edits) {
            throw new UnprocessableEntityHttpException('Choose at least one session to move.');
        }
        $newId = bin2hex(random_bytes(6));
        $directory = $this->files->path($newId);
        try {
            $this->db->transactional(function () use ($id, $newId, $directory, $edits): void {
                $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [RecordCleanup::SCHEDULING_LOCK]);
                $source = $this->db->fetchAssociative('SELECT * FROM timetable_runs WHERE id = ? FOR UPDATE', [$id]);
                if ($source === false) {
                    throw new NotFoundHttpException('Run not found.');
                }
                if ($source['status'] !== 'succeeded' || !$source['result_json']) {
                    throw new ConflictHttpException('Only a succeeded run with a result can be edited.');
                }
                $sourceView = $this->catalog->read('/timetable/runs/'.$id, []);
                $visible = array_fill_keys(array_column($sourceView['result']['entries'] ?? [], 'session_id'), true);
                $result = json_decode($source['result_json'], true, flags: JSON_THROW_ON_ERROR);
                $indices = array_flip(array_column($result['entries'], 'session_id'));
                $faculty = array_column($this->records->read('/faculty', []), null, 'employee_id');
                $rooms = array_column($this->records->read('/rooms', []), null, 'code');
                foreach ($edits as $edit) {
                    $session = $edit['session_id'];
                    if (!isset($visible[$session], $indices[$session])) {
                        throw new AccessDeniedHttpException('A selected session is outside your timetable scope.');
                    }
                    $entry = &$result['entries'][$indices[$session]];
                    $member = $edit['faculty_code'] ?? $entry['faculty_code'];
                    $room = $edit['room'];
                    if ($room !== null && !($rooms[$room]['is_active'] ?? false)) {
                        throw new UnprocessableEntityHttpException('Choose an available room in your scope.');
                    }
                    if ($member !== $entry['faculty_code']) {
                        if (!($faculty[$member]['is_active'] ?? false)) {
                            throw new UnprocessableEntityHttpException('Choose an active faculty member in your scope.');
                        }
                        $entry['faculty_code'] = $member;
                        $entry['faculty'] = $faculty[$member]['name'];
                        $entry['faculty_designation'] = $faculty[$member]['designation'];
                    }
                    $duration = $entry['end_period'] - $entry['start_period'];
                    $entry['day'] = $edit['day'];
                    $entry['start_period'] = $edit['start_period'];
                    $entry['end_period'] = $edit['start_period'] + $duration;
                    $entry['room'] = $room;
                    unset($entry);
                }
                $result = $this->validate($id, $result);
                $violations = count($result['validation']['violations']);
                $this->filesystem->mkdir($directory, 0700);
                $files = [];
                foreach (['config_snapshot.json', 'input_snapshot.json'] as $file) {
                    if ($path = $this->files->snapshot($id, $file)) {
                        $this->filesystem->copy($path, $directory.'/'.$file);
                        $files[] = $file;
                    }
                }
                $this->db->executeStatement(<<<'SQL'
                    INSERT INTO timetable_runs
                    (id, status, stage, executor, started_at, finished_at, elapsed_seconds, max_time_seconds, session_count,
                     solver_status, cancel_requested, published, is_edited, source_run_id, error_summary, log, result_json, files_json)
                    VALUES (?, ?, 'done', 'symfony', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 0, ?, ?, ?,
                            false, false, true, ?, ?, ?, CAST(? AS jsonb), CAST(? AS jsonb))
                    SQL, [$newId, $result['validation']['is_valid'] ? 'succeeded' : 'failed',
                    $source['max_time_seconds'], $source['session_count'], $source['solver_status'], $id,
                    $violations ? "$violations hard-rule failure(s) in the edited timetable." : null,
                    "Derived from run $id via manual edit\n", json_encode($result, JSON_THROW_ON_ERROR),
                    json_encode($files, JSON_THROW_ON_ERROR)]);
            });
        } catch (\Throwable $error) {
            $this->filesystem->remove($directory);
            throw $error;
        }

        return $this->catalog->read('/timetable/runs/'.$newId, []);
    }

    public function validate(string $id, array $result): array
    {
        $path = $this->files->snapshot($id, 'config_snapshot.json');
        $config = $path === null ? $this->settings->payload()->config : json_decode(file_get_contents($path), flags: JSON_THROW_ON_ERROR);
        $python = str_starts_with($this->python, '/') ? $this->python : $this->root.'/'.$this->python;
        $process = new Process([$python, '-m', 'app.validate_job'], $this->root,
            ['DATABASE_URL' => $this->databaseUrl], json_encode(['config' => $config, 'result' => $result], JSON_THROW_ON_ERROR), 45);
        try {
            $process->run();
        } catch (\Symfony\Component\Process\Exception\RuntimeException $error) {
            throw new ServiceUnavailableHttpException(null, 'The timetable validator is unavailable.', $error);
        }
        $output = $process->isSuccessful() ? json_decode($process->getOutput(), true) : null;
        if (isset($output['error'])) {
            throw new UnprocessableEntityHttpException($output['error']);
        }

        return $output['result'] ?? throw new ServiceUnavailableHttpException(null, 'The timetable validator is unavailable.');
    }
}
