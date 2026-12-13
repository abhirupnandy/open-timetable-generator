<?php

namespace App\Controller;

use App\Security\Account;
use App\Security\PortalVoter;
use App\Timetable\TimetableService;
use Symfony\Bundle\FrameworkBundle\Controller\AbstractController;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Routing\Attribute\Route;
use Symfony\Component\Security\Http\Attribute\IsGranted;

#[Route('/api/v1')]
#[IsGranted(PortalVoter::TIMETABLE)]
final class SchedulingApiController extends AbstractController
{
    #[Route('/auth/me', methods: ['GET'], format: 'json')]
    public function user(): JsonResponse
    {
        /** @var Account $account */
        $account = $this->getUser();

        return $this->json([
            'id' => $account->id, 'username' => $account->username, 'full_name' => $account->fullName,
            'role' => $account->role, 'school_id' => $account->schoolId, 'school_name' => $account->schoolName,
            'faculty_employee_id' => $account->facultyCode, 'student_enrollment_number' => $account->studentEnrollment,
            'can_view_school_timetables' => $account->canViewSchoolTimetables,
        ], headers: ['Cache-Control' => 'private, no-store']);
    }

    #[Route('/{path}', methods: ['GET'], requirements: [
        'path' => '(?:schools|courses|faculty|rooms|subjects|groups|assignments)(?:/\d+)?|rooms/availability|timetable/runs(?:/[\w-]+)?',
    ], format: 'json')]
    public function read(string $path, Request $request, TimetableService $timetable): JsonResponse
    {
        try {
            return $this->json($timetable->read('/'.$path, $request->query->all()), headers: ['Cache-Control' => 'private, no-store']);
        } catch (HttpExceptionInterface $error) {
            return $this->json(['detail' => $error->getMessage()], $error->getStatusCode(), ['Cache-Control' => 'private, no-store']);
        }
    }

    #[Route('/timetable/runs/{id}/files/{file}', methods: ['GET'], requirements: [
        'id' => '[A-Za-z0-9_-]{1,32}', 'file' => '[A-Za-z0-9_.-]+',
    ])]
    public function exportFile(string $id, string $file, TimetableService $timetable): Response
    {
        return $timetable->download($id, $file);
    }
}
