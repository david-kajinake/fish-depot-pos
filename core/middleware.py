"""Authentication middleware for server-rendered dashboard pages."""
from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import redirect
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

from api.authentication import ActiveUserJWTAuthentication


class LoginRequiredMiddleware:
    """Require a valid browser JWT cookie for protected dashboard pages.

    API requests are intentionally exempt: DRF must return JSON 401/403
    responses to JWT clients, never an HTML redirect.
    """

    access_cookie_name = 'fish_depot_access'
    exempt_prefixes = ('/login/', '/logout/', '/api/', '/static/', '/media/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info.startswith(self.exempt_prefixes):
            return self.get_response(request)

        access_token = request.COOKIES.get(self.access_cookie_name)
        if not access_token:
            return self._redirect_to_login(request)

        try:
            authenticator = ActiveUserJWTAuthentication()
            request.user = authenticator.get_user(authenticator.get_validated_token(access_token))
        except (InvalidToken, TokenError, AuthenticationFailed):
            response = self._redirect_to_login(request)
            response.delete_cookie(self.access_cookie_name, path='/')
            return response
        return self.get_response(request)

    @staticmethod
    def _redirect_to_login(request):
        return redirect(f'{settings.LOGIN_URL}?{urlencode({"next": request.get_full_path()})}')


# Backward-compatible name for deployments that already reference it.
GlobalLoginRequiredMiddleware = LoginRequiredMiddleware


    




