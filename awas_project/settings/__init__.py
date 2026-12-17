"""
Pick the settings for this environment.

DJANGO_ENV=production -> prod.py (hosting). Anything else -> dev.py (your PC).
DJANGO_SETTINGS_MODULE stays "awas_project.settings" everywhere.
"""
from decouple import config

if config('DJANGO_ENV', default='development') == 'production':
    from .prod import *  # noqa: F401,F403
else:
    from .dev import *  # noqa: F401,F403
