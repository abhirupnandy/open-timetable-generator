<?php

namespace App\Timetable;

use App\Security\PortalVoter;
use Doctrine\DBAL\ArrayParameterType;
use Doctrine\DBAL\Connection;
use Psr\Log\LoggerInterface;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\Filesystem\Filesystem;
use Symfony\Component\HttpFoundation\BinaryFileResponse;
use Symfony\Component\HttpFoundation\ResponseHeaderBag;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;
use Symfony\Component\HttpKernel\Exception\ConflictHttpException;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;
use Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException;
use Symfony\Component\Security\Core\Authorization\AuthorizationCheckerInterface;

final readonly class RunFiles
{
    private const ARTIFACTS = ['config_snapshot.json', 'input_snapshot.json', 'score_report.json'];

    public function __construct(
        private Connection $db,
        private Filesystem $filesystem,
        private AuthorizationCheckerInterface $authorization,
        private LoggerInterface $logger,
        #[Autowire('%kernel.project_dir%/..')] private string $projectRoot,
        #[Autowire('%env(TIMETABLE_OUTPUT_DIR)%')] private string $outputDir,
    ) {
    }

    public function path(string $id): string
    {
        if (!preg_match('/^[A-Za-z0-9_-]{1,32}$/D', $id)) {
            throw new UnprocessableEntityHttpException('Select valid timetable runs.');
        }
        $root = str_starts_with($this->outputDir, '/') ? $this->outputDir : $this->projectRoot.'/'.$this->outputDir;

        return $root.'/runs/'.$id;
    }

    public function artifact(string $id, string $file): BinaryFileResponse
    {
        $this->requireAdmin();
        $files = $this->db->fetchOne('SELECT files_json FROM timetable_runs WHERE id = ?', [$id]);
        if ($files === false || !in_array($file, self::ARTIFACTS, true)
            || !in_array($file, json_decode($files, true, flags: JSON_THROW_ON_ERROR) ?? [], true)) {
            throw new NotFoundHttpException('File not found.');
        }
        $path = $this->snapshot($id, $file) ?? throw new NotFoundHttpException('File not found.');
        $response = new BinaryFileResponse($path, headers: ['Content-Type' => 'application/json']);
        $response->setContentDisposition(ResponseHeaderBag::DISPOSITION_ATTACHMENT, $file);
        $response->headers->set('Cache-Control', 'private, no-store');

        return $response;
    }

    public function snapshot(string $id, string $file): ?string
    {
        $directory = $this->path($id);
        $path = $directory.'/'.$file;

        return in_array($file, self::ARTIFACTS, true) && !is_link($directory) && !is_link($path) && is_file($path) ? $path : null;
    }

    public function delete(array $ids): array
    {
        $this->requireAdmin();
        if (!$ids || count($ids) > 100) {
            throw new UnprocessableEntityHttpException('Select between 1 and 100 timetable runs.');
        }
        $ids = array_values(array_unique($ids));
        foreach ($ids as $id) {
            $this->path($id);
        }
        $staged = [];
        $trash = null;
        try {
            $this->db->transactional(function () use ($ids, &$trash, &$staged): void {
                $rows = $this->db->fetchAllAssociative('SELECT id, status FROM timetable_runs
                    WHERE id IN (?) ORDER BY id FOR UPDATE', [$ids], [ArrayParameterType::STRING]);
                if (count($rows) !== count($ids)) {
                    throw new NotFoundHttpException('A selected timetable run no longer exists.');
                }
                if (in_array('running', array_column($rows, 'status'), true)) {
                    throw new ConflictHttpException('Cancel or wait for running runs before deleting them.');
                }
                foreach ($rows as $row) {
                    $source = $this->path($row['id']);
                    if (!file_exists($source) && !is_link($source)) {
                        continue;
                    }
                    if ($trash === null) {
                        $trash = dirname($source).'/.delete-'.bin2hex(random_bytes(12));
                        $this->filesystem->mkdir($trash, 0700);
                    }
                    $target = $trash.'/'.$row['id'];
                    $this->filesystem->rename($source, $target);
                    $staged[$source] = $target;
                }
                $this->db->executeStatement('DELETE FROM timetable_runs WHERE id IN (?)', [$ids], [ArrayParameterType::STRING]);
            });
        } catch (\Throwable $error) {
            foreach (array_reverse($staged, true) as $source => $target) {
                $this->filesystem->rename($target, $source);
            }
            if ($trash !== null) {
                $this->filesystem->remove($trash);
            }
            throw $error;
        }
        $cleanupPending = false;
        if ($trash !== null) {
            try {
                $this->filesystem->remove($trash);
            } catch (\RuntimeException $error) {
                $this->logger->error('Could not purge timetable run files.', ['exception' => $error, 'path' => $trash]);
                $cleanupPending = true;
            }
        }

        return ['deleted' => count($ids), 'cleanup_pending' => $cleanupPending];
    }

    private function requireAdmin(): void
    {
        if (!$this->authorization->isGranted(PortalVoter::GLOBAL_ADMIN)) {
            throw new AccessDeniedHttpException();
        }
    }
}
