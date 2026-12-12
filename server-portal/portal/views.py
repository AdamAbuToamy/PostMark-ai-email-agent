import base64
import json
from urllib.request import ProxyHandler, Request, build_opener
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from .origins import mutation_origin_allowed


class OwnerLogin(LoginView):
    template_name = 'login.html'
    redirect_authenticated_user = True


class OwnerLogout(LogoutView):
    http_method_names = ['post', 'options']


def owner(request):
    return request.user.is_authenticated and request.user.is_active and request.user.username == 'adam'


def backend_authorization():
    password = settings.BACKEND_SECRET.read_text().strip()
    return 'Basic ' + base64.b64encode((settings.BACKEND_USER + ':' + password).encode()).decode()


@never_cache
@require_GET
@login_required
def home(request):
    if not owner(request):
        return HttpResponse(status=403)
    registry = settings.STATE / 'apps.json'
    apps = []
    for item in json.loads(registry.read_text()) if registry.exists() else []:
        # Only deployed, explicitly registered applications are displayed.
        if item.get('id') != 'email-agent':
            continue
        online = False
        try:
            opener = build_opener(ProxyHandler({}))
            with opener.open(Request('http://email-agent:8000/api/accounts', headers={
                    'Host':'127.0.0.1:8000','Authorization':backend_authorization()}), timeout=2) as response:
                online = response.status == 200 and {'personal','university'} <= {row['id'] for row in json.load(response)}
        except (OSError, ValueError):
            pass
        apps.append({'name':'Email Agent', 'url':'/apps/email-agent/', 'online':online})
    return render(request, 'home.html', {'apps':apps})


@never_cache
@require_GET
def verify(request):
    if not owner(request):
        return HttpResponse(status=401)
    method = request.headers.get('X-Portal-Method', 'GET')
    navigation = method in ('GET','HEAD') and request.headers.get('Sec-Fetch-Mode') == 'navigate' and request.headers.get('Sec-Fetch-Dest') == 'document'
    if request.headers.get('Sec-Fetch-Site') == 'cross-site' and not navigation:
        return HttpResponse(status=403)
    if method not in ('GET', 'HEAD', 'OPTIONS') and not mutation_origin_allowed(request,settings):
        return HttpResponse(status=403)
    response = HttpResponse(status=204)
    response['X-Backend-Authorization'] = backend_authorization()
    return response


def health(request):
    return JsonResponse({'status':'ok'})
