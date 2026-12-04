from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .openapi import openapi_document


@require_safe
def swagger_ui(request):
    return render(request, "api_docs.html")


@require_safe
def schema(request):
    return JsonResponse(openapi_document())
