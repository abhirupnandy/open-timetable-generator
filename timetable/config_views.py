from __future__ import annotations

import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from accounts.scope import user_school_ids
from app.core.timetable_config import ConfigStore, TimetableConfig, TimetableConfigError
from records.views import _staff

_store = ConfigStore()


def _payload(config: TimetableConfig) -> dict:
    return {
        "config": config.model_dump(mode="json"),
        "summary": config.summary_lines(),
        "enabled_optional_hard_constraints": config.enabled_optional_hard_constraints(),
    }


def config(request):
    user, error = _staff(request)
    if error:
        return error
    if request.method == "GET":
        return JsonResponse(_payload(_store.load()))
    if request.method != "PUT":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    if user_school_ids(user) is not None:
        return JsonResponse(
            {"detail": "Only the global administrator can change constraints"}, status=403
        )
    try:
        parsed = TimetableConfig.model_validate(json.loads(request.body or "{}"))
        saved = _store.save(parsed)
    except (ValueError, json.JSONDecodeError) as exc:
        detail = str(exc)
        if isinstance(exc, TimetableConfigError):
            detail = str(exc)
        return JsonResponse({"detail": detail}, status=422)
    return JsonResponse(_payload(saved))


def schema(request):
    _, error = _staff(request)
    if error:
        return error
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    return JsonResponse(TimetableConfig.model_json_schema())


@csrf_exempt
def reset(request):
    user, error = _staff(request)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    if user_school_ids(user) is not None:
        return JsonResponse(
            {"detail": "Only the global administrator can reset constraints"}, status=403
        )
    return JsonResponse(_payload(_store.reset()))
