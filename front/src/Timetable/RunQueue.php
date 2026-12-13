<?php

namespace App\Timetable;

use Doctrine\DBAL\Connection;
use Doctrine\DBAL\Exception\UniqueConstraintViolationException;
use Symfony\Component\Filesystem\Filesystem;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;

final readonly class RunQueue
{
    public function __construct(
        private Connection $db,
        private Filesystem $filesystem,
        private string $projectRoot,
        private string $outputDir,
        private string $python,
        private string $databaseUrl,
        private ?RunEditor $editor = null,
    ) {
    }

    public function enqueue(array $config): string
    {
        $limit = $config['solver']['max_time_seconds'] ?? null;
        if (!is_numeric($limit) || !is_finite((float) $limit) || $limit <= 0 || $limit > 604800) {
            throw new UnprocessableEntityHttpException('The solver time limit must be between 0 and 604800 seconds.');
        }

        $id = bin2hex(random_bytes(6));
        $directory = $this->directory($id);
        $this->filesystem->mkdir($directory, 0700);
        try {
            $this->filesystem->dumpFile($directory.'/config_snapshot.json', json_encode($config, JSON_THROW_ON_ERROR));
            $this->db->transactional(function () use ($id, $limit): void {
                $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [RecordCleanup::SCHEDULING_LOCK]);
                $this->db->executeStatement(<<<'SQL'
                    INSERT INTO timetable_runs
                        (id, status, executor, stage, started_at, max_time_seconds, elapsed_seconds,
                         session_count, cancel_requested, published, is_edited, log, files_json)
                    VALUES
                        (?, 'running', 'symfony', 'queued', CURRENT_TIMESTAMP, ?, 0,
                         0, false, false, false, 'Run requested in Symfony', '[]'::jsonb)
                    SQL, [$id, $limit]);
            });
        } catch (\Throwable $error) {
            $this->filesystem->remove($directory);
            if ($error instanceof UniqueConstraintViolationException && str_contains($error->getMessage(), 'uq_timetable_runs_running')) {
                throw new ConflictHttpException('A timetable run is already in progress.', $error);
            }
            throw $error;
        }

        return $id;
    }

    public function workOne(): ?string
    {
        $this->db->executeStatement(<<<'SQL'
            UPDATE timetable_runs
            SET status = 'failed', stage = 'failed', finished_at = CURRENT_TIMESTAMP,
                error_summary = 'The Symfony solver worker stopped reporting progress.'
            WHERE executor = 'symfony' AND status = 'running' AND stage <> 'queued'
              AND EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - started_at)) > elapsed_seconds + 45
            SQL);
        $run = $this->db->fetchAssociative(<<<'SQL'
            WITH pending AS (
                SELECT id FROM timetable_runs
                WHERE executor = 'symfony' AND status = 'running' AND stage = 'queued'
                ORDER BY started_at LIMIT 1 FOR UPDATE SKIP LOCKED
            )
            UPDATE timetable_runs
            SET stage = 'loading', pid = ?, elapsed_seconds = EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - started_at))
            WHERE id = (SELECT id FROM pending)
            RETURNING id, max_time_seconds, cancel_requested
            SQL, [getmypid()]);
        if ($run === false) {
            return null;
        }
        $id = $run['id'];
        try {
            if ($run['cancel_requested']) {
                $this->fail($id, 'Run cancelled by request.');
            } else {
                $this->solve($id, (float) $run['max_time_seconds']);
            }
        } catch (\Throwable $error) {
            $this->fail($id, $error->getMessage());
        }

        return $id;
    }

    public function cancelIfOwned(string $id): bool
    {
        if ($this->databaseUrl === '') {
            return false;
        }
        $changed = $this->db->executeStatement(<<<'SQL'
            UPDATE timetable_runs
            SET cancel_requested = true, log = log || E'\nCancellation requested'
            WHERE id = ? AND executor = 'symfony' AND status = 'running' AND NOT cancel_requested
            SQL, [$id]);
        if ($changed > 0) {
            return true;
        }
        $run = $this->db->fetchAssociative(
            "SELECT status, cancel_requested FROM timetable_runs WHERE id = ? AND executor = 'symfony'",
            [$id],
        );
        if ($run === false) {
            return false;
        }
        if ($run['status'] !== 'running') {
            throw new ConflictHttpException('The run is no longer running.');
        }

        return (bool) $run['cancel_requested'];
    }

    public function publishIfOwned(string $id, bool $published): bool
    {
        if ($this->databaseUrl === '') {
            return false;
        }
        try {
            return $this->db->transactional(function () use ($id, $published): bool {
                $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [RecordCleanup::SCHEDULING_LOCK]);
                $run = $this->db->fetchAssociative(<<<'SQL'
                    SELECT status, is_edited, result_json, result_json->'validation'->>'is_valid' AS valid
                    FROM timetable_runs WHERE id = ? FOR UPDATE
                    SQL, [$id]);
                if ($run === false) {
                    return false;
                }
                if ($published) {
                    if ($run['status'] !== 'succeeded' || $run['valid'] !== 'true') {
                        throw new ConflictHttpException('Only a validated, succeeded run can be published.');
                    }
                    if ($run['is_edited'] && $this->editor !== null) {
                        $result = $this->editor->validate($id, json_decode($run['result_json'], true, flags: JSON_THROW_ON_ERROR));
                        if (!$result['validation']['is_valid']) {
                            throw new ConflictHttpException('This timetable has hard constraint violations.');
                        }
                        $this->db->executeStatement('UPDATE timetable_runs SET result_json = CAST(? AS jsonb) WHERE id = ?',
                            [json_encode($result, JSON_THROW_ON_ERROR), $id]);
                    }
                    $this->db->executeStatement(
                        'UPDATE timetable_runs SET published = false WHERE published AND id <> ?', [$id],
                    );
                }
                $this->db->executeStatement(
                    'UPDATE timetable_runs SET published = CAST(? AS boolean) WHERE id = ?',
                    [$published ? 'true' : 'false', $id],
                );

                return true;
            });
        } catch (UniqueConstraintViolationException $error) {
            throw new ConflictHttpException('Another timetable was published concurrently. Try again.', $error);
        }
    }

    private function solve(string $id, float $timeLimit): void
    {
        $directory = $this->directory($id);
        $process = proc_open(
            [$this->rootedPath($this->python), '-m', 'app.solve_job',
                '--config', $directory.'/config_snapshot.json',
                '--output-dir', $directory, '--history-dir', $this->rootedPath($this->outputDir)],
            [0 => ['file', '/dev/null', 'r'], 1 => ['pipe', 'w'], 2 => ['file', $directory.'/solver.log', 'a']],
            $pipes,
            $this->projectRoot,
            [...getenv(), 'DATABASE_URL' => $this->databaseUrl],
        );
        if (!is_resource($process)) {
            throw new \RuntimeException('The solver worker could not be started.');
        }
        stream_set_blocking($pipes[1], false);
        $started = hrtime(true);
        $interrupt = null;
        $buffer = '';
        try {
            do {
                $buffer .= stream_get_contents($pipes[1]);
                while (($newline = strpos($buffer, "\n")) !== false) {
                    $this->recordEvent($id, substr($buffer, 0, $newline));
                    $buffer = substr($buffer, $newline + 1);
                }
                $status = proc_get_status($process);
                if (!$status['running']) {
                    break;
                }
                $elapsed = (hrtime(true) - $started) / 1e9;
                $run = $this->db->fetchAssociative(<<<'SQL'
                    UPDATE timetable_runs
                    SET elapsed_seconds = EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - started_at))
                    WHERE id = ? AND status = 'running' AND pid = ?
                    RETURNING cancel_requested
                    SQL, [$id, getmypid()]);
                if ($interrupt === null && ($run === false || $run['cancel_requested'] || $elapsed > $timeLimit + 60)) {
                    $interrupt = $elapsed;
                    proc_terminate($process, 15);
                } elseif ($interrupt !== null && $elapsed > $interrupt + 5) {
                    proc_terminate($process, 9);
                }
                usleep(250_000);
            } while (true);
            $buffer .= stream_get_contents($pipes[1]);
            foreach (explode("\n", trim($buffer)) as $line) {
                $this->recordEvent($id, $line);
            }
        } finally {
            fclose($pipes[1]);
            if (proc_get_status($process)['running']) {
                proc_terminate($process, 9);
            }
            proc_close($process);
        }

        $resultPath = $directory.'/solver-result.json';
        if (!is_file($resultPath)) {
            throw new \RuntimeException('The solver worker exited before returning a result.');
        }
        $result = json_decode(file_get_contents($resultPath), true, flags: JSON_THROW_ON_ERROR);
        if (($result['version'] ?? null) !== 1 || ($result['status'] ?? null) !== 'succeeded'
            || ($result['result']['validation']['is_valid'] ?? null) !== true
        ) {
            throw new \RuntimeException($result['detail'] ?? 'The solver did not return a valid timetable.');
        }
        $completed = $this->db->executeStatement(<<<'SQL'
            UPDATE timetable_runs SET
                status = 'succeeded', stage = 'done', finished_at = CURRENT_TIMESTAMP,
                elapsed_seconds = EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - started_at)),
                solver_status = ?, session_count = ?, total_weighted_penalty = ?,
                result_json = CAST(? AS jsonb), files_json = CAST(? AS jsonb),
                log = log || E'\nRun completed successfully'
            WHERE id = ? AND status = 'running' AND pid = ? AND NOT cancel_requested
            SQL, [
            $result['solver_status'], $result['session_count'], $result['total_weighted_penalty'],
            json_encode($result['result'], JSON_THROW_ON_ERROR),
            json_encode(['config_snapshot.json', 'input_snapshot.json', 'score_report.json'], JSON_THROW_ON_ERROR),
            $id, getmypid(),
        ]);
        if ($completed === 0) {
            $this->fail($id, 'Run cancelled by request.');
        }
    }

    private function recordEvent(string $id, string $line): void
    {
        $event = json_decode($line, true);
        if (!is_array($event) || !is_string($event['message'] ?? null)
            || !in_array($event['stage'] ?? null, ['loading', 'solving', 'validating', 'failed'], true)
        ) {
            return;
        }
        $this->db->executeStatement(<<<'SQL'
            UPDATE timetable_runs SET stage = ?, log = log || E'\n' || ?,
                session_count = COALESCE(CAST(? AS integer), session_count)
            WHERE id = ? AND status = 'running' AND pid = ?
            SQL, [$event['stage'], $event['message'], $event['session_count'] ?? null, $id, getmypid()]);
    }

    private function fail(string $id, string $detail): void
    {
        $this->db->executeStatement(<<<'SQL'
            UPDATE timetable_runs SET status = 'failed', stage = 'failed', finished_at = CURRENT_TIMESTAMP,
                elapsed_seconds = EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - started_at)),
                error_summary = split_part(?, E'\n', 1), error_detail = ?, log = log || E'\nFAILED: ' || ?
            WHERE id = ? AND status = 'running' AND pid = ?
            SQL, [$detail, $detail, $detail, $id, getmypid()]);
    }

    private function directory(string $id): string
    {
        return $this->rootedPath($this->outputDir).'/runs/'.$id;
    }

    private function rootedPath(string $path): string
    {
        return str_starts_with($path, '/') ? $path : $this->projectRoot.'/'.$path;
    }
}
