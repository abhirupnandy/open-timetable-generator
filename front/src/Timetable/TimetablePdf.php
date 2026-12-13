<?php

namespace App\Timetable;

use Dompdf\Dompdf;
use Dompdf\Options;
use Symfony\Component\HttpFoundation\Response;
use Twig\Environment;

final readonly class TimetablePdf
{
    public function __construct(
        private RunCatalog $runs,
        private PrintLayout $layout,
        private Environment $twig,
    ) {
    }

    public function download(string $id, array $query): ?Response
    {
        $by = $query['by'];
        $run = $this->runs->printable($id, $by, $query);
        if ($run === null) {
            return null;
        }
        $body = $this->render($run, $by, $query['entity'] ?? null);
        $disposition = ($query['download'] ?? null) === 'true' ? 'attachment' : 'inline';

        return new Response($body, 200, [
            'Content-Type' => 'application/pdf',
            'Content-Disposition' => sprintf('%s; filename="timetable_%s_%s.pdf"', $disposition, $by, $id),
            'Cache-Control' => 'private, no-store',
            'X-Content-Type-Options' => 'nosniff',
        ]);
    }

    private function render(array $run, string $by, ?string $entity): string
    {
        $options = new Options();
        $options->setIsRemoteEnabled(false);
        $options->setIsPhpEnabled(false);
        $options->setIsJavascriptEnabled(false);
        $options->setIsFontSubsettingEnabled(true);
        $pdf = new Dompdf($options);
        $pdf->setPaper('A4', 'landscape');
        $pdf->loadHtml($this->twig->render(
            'portal/print/timetable.html.twig',
            $this->layout->build($run['result'], $by, $entity) + ['run_id' => $run['id']],
        ), 'UTF-8');
        $pdf->render();
        $started = (new \DateTimeImmutable($run['started_at']))->setTimezone(new \DateTimeZone('UTC'));
        $canvas = $pdf->getCanvas();
        $font = $pdf->getFontMetrics()->getFont('Helvetica');
        $y = $canvas->get_height() - 24;
        $canvas->page_text(28, $y, 'Run '.$run['id'].' | generated '.$started->format('d M Y H:i').' UTC', $font, 7);
        $canvas->page_text($canvas->get_width() - 82, $y, 'Page {PAGE_NUM} of {PAGE_COUNT}', $font, 7);

        return $pdf->output();
    }
}
