"""
Django Development settings for config project.

Loads shared settings from `config.settings_base` and reads local secrets
and database credentials from environment variables (or a local `.env` file).
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .settings_base import *  # noqa: F401, F403


def _load_local_env(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding='utf-8').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_local_env(BASE_DIR / '.env')  # noqa: F405


def _get_env_or_error(name: str) -> str:
    value = os.environ.get(name, '').strip()
    if not value:
        raise ImproperlyConfigured(
            f'Missing required Development environment variable: {name}. '
            f'Set it in your environment or local .env file.'
        )
    return value


SECRET_KEY = _get_env_or_error('SECRET_KEY')

DEBUG = os.environ.get('DEBUG', 'True').strip().lower() in ('1', 'true', 'yes')

_raw_hosts = os.environ.get('ALLOWED_HOSTS', '')
ALLOWED_HOSTS = [h.strip() for h in _raw_hosts.split(',') if h.strip()]

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('DB_NAME', 'aspu_db').strip() or 'aspu_db',
        'USER': os.environ.get('DB_USER', 'postgres').strip() or 'postgres',
        'PASSWORD': _get_env_or_error('DB_PASSWORD'),
        'HOST': os.environ.get('DB_HOST', 'localhost').strip() or 'localhost',
        'PORT': os.environ.get('DB_PORT', '5432').strip() or '5432',
    }
}

SIMPLE_JWT = {
    **SIMPLE_JWT,  # noqa: F405
    'SIGNING_KEY': SECRET_KEY,
}
