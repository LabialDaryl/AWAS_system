"""Development settings: your own computer. Never used on a public server."""
from .base import *  # noqa: F401,F403
from .base import config

DEBUG = config('DEBUG', default=True, cast=bool)
SECRET_KEY = config('SECRET_KEY', default='django-insecure-change-this-in-production')
