"""
Django Demo environment settings for external hosting.

Usage:
    DJANGO_SETTINGS_MODULE=config.settings_demo
"""

import os

from django.core.exceptions import ImproperlyConfigured

from .settings_base import *  # noqa: F401, F403


def get_required_env(name: str) -> str:
    value = os.environ.get(name, '').strip()
    if not value:
        raise ImproperlyConfigured(
            f'Missing required Demo environment variable: {name}'
        )
    return value


def parse_csv_env(name: str, *, required: bool = False) -> list[str]:
    raw = get_required_env(name) if required else os.environ.get(name, '')
    items = [item.strip() for item in raw.split(',') if item.strip()]
    if required and not items:
        raise ImproperlyConfigured(
            f'Demo environment variable {name} must contain at least one value.'
        )
    return items


DEBUG = False

SECRET_KEY = get_required_env('SECRET_KEY')

ALLOWED_HOSTS = parse_csv_env('ALLOWED_HOSTS', required=True)

CSRF_TRUSTED_ORIGINS = parse_csv_env('CSRF_TRUSTED_ORIGINS', required=False)

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': get_required_env('DB_NAME'),
        'USER': get_required_env('DB_USER'),
        'PASSWORD': get_required_env('DB_PASSWORD'),
        'HOST': get_required_env('DB_HOST'),
        'PORT': os.environ.get('DB_PORT', '5432').strip() or '5432',
        'CONN_MAX_AGE': 60,
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': {
            'sslmode': os.environ.get('DB_SSLMODE', 'require').strip() or 'require',
        },
    }
}

SIMPLE_JWT = {
    **SIMPLE_JWT,  # noqa: F405
    'SIGNING_KEY': SECRET_KEY,
}

STATIC_ROOT = BASE_DIR / 'staticfiles'  # noqa: F405

# HTTPS & Reverse Proxy Security
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
USE_X_FORWARDED_HOST = True
SECURE_SSL_REDIRECT = (
    os.environ.get('SECURE_SSL_REDIRECT', 'True').strip().lower()
    in ('1', 'true', 'yes')
)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 3600
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
