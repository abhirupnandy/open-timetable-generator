class ApiCompatibilityCsrfBypass:
    """Keep the legacy token-authenticated API compatible with React clients.

    The `/api/v1/` surface authenticates with the existing signed bearer/cookie
    token contract rather than Django sessions. Template/admin views retain the
    normal CSRF middleware.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/api/v1/"):
            request._dont_enforce_csrf_checks = True
        return self.get_response(request)
