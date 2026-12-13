<?php

namespace App\Timetable;

use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;

final readonly class TimetableService
{
    public function __construct(
        private RunCatalog $runs,
        private SchoolRecords $records,
        private RecordEditor $editor,
        private RunFiles $files,
        private RunEditor $runEditor,
        private RunWorkbook $runWorkbook,
    ) {
    }

    public function read(string $path, array $query = []): array
    {
        return $this->runs->read($path, $query) ?? $this->records->read($path, $query)
            ?? throw new NotFoundHttpException('Scheduling record not found.');
    }

    public function saveRecord(string $resource, ?int $id, array $values): void
    {
        $this->editor->save($resource, $id, $values);
    }

    public function deleteRecords(string $resource, array $ids): void
    {
        $this->editor->delete($resource, $ids);
    }

    public function deleteRuns(array $ids): array
    {
        return $this->files->delete($ids);
    }

    public function editRun(string $id, array $edits): array
    {
        return $this->runEditor->move($id, $edits);
    }

    public function download(string $id, string $file): Response
    {
        return $this->runs->csv("/timetable/runs/$id/files/$file")
            ?? $this->runWorkbook->download($id, $file)
            ?? $this->files->artifact($id, $file);
    }
}
