import os
from pathlib import Path
from urllib.parse import urlsplit
from .origins import exact_origin

BASE_DIR = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get('PORTAL_STATE', '/state'))
ORIGIN, primary_host = exact_origin(os.environ.get('PORTAL_ORIGIN', 'http://adamserver'))
parsed = urlsplit(ORIGIN)
if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username
        or parsed.password or parsed.path or parsed.query or parsed.fragment):
    raise ValueError('PORTAL_ORIGIN must be one exact HTTP(S) origin')
SECRET_KEY = (STATE / 'secret-key').read_text().strip()
DEBUG = False
ADDITIONAL_ORIGINS = tuple(exact_origin(v.strip())[0] for v in os.environ.get('PORTAL_ADDITIONAL_ORIGINS','').split(',') if v.strip())
if any(urlsplit(v).scheme!=parsed.scheme for v in ADDITIONAL_ORIGINS):
    raise ValueError('Portal aliases must use the primary origin scheme')
ALLOWED_HOSTS = list(dict.fromkeys([primary_host, *(urlsplit(v).hostname for v in ADDITIONAL_ORIGINS), '127.0.0.1', 'portal']))
INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'django.contrib.sessions', 'portal']
MIDDLEWARE = ['django.middleware.security.SecurityMiddleware', 'portal.middleware.PortalBoundaryMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware', 'django.middleware.clickjacking.XFrameOptionsMiddleware']
ROOT_URLCONF = 'portal.urls'
TEMPLATES = [{'BACKEND':'django.template.backends.django.DjangoTemplates',
    'DIRS':[BASE_DIR / 'portal/templates'], 'APP_DIRS':True,
    'OPTIONS':{'context_processors':['django.template.context_processors.request', 'django.contrib.auth.context_processors.auth']}}]
DATABASES = {'default':{'ENGINE':'django.db.backends.sqlite3', 'NAME':STATE / 'portal.sqlite3', 'OPTIONS':{'timeout':20}}}
PASSWORD_HASHERS = ['django.contrib.auth.hashers.Argon2PasswordHasher']
AUTH_PASSWORD_VALIDATORS = [{'NAME':'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS':{'min_length':12}}]
SESSION_ENGINE = 'django.contrib.sessions.backends.db'
SESSION_COOKIE_NAME = 'server_portal_session'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Strict'
SESSION_COOKIE_SECURE = parsed.scheme == 'https'
SESSION_COOKIE_AGE = 12 * 3600
SESSION_COOKIE_DOMAIN = None
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = 'Strict'
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_TRUSTED_ORIGINS = [ORIGIN, *ADDITIONAL_ORIGINS]
LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/login/'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
USE_TZ = True
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
BACKEND_SECRET = Path(os.environ.get('EMAIL_BACKEND_SECRET', '/run/secrets/email_backend'))
BACKEND_USER = os.environ.get('EMAIL_BACKEND_USER', 'adam')
MONITOR_DATABASE = Path(os.environ.get('PORTAL_MONITOR_DATABASE','/email-data/email_agent.db'))
