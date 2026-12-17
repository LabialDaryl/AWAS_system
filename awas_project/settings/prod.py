"""
Production settings (DJANGO_ENV=production). Used on the staging and live servers.

Required environment variables: SECRET_KEY, DATABASE_URL, ALLOWED_HOSTS
(on Render, its own hostname is added automatically).
Optional: CSRF_TRUSTED_ORIGINS, SENTRY_DSN, R2_* (uploaded files), SMS and email.
"""
from decouple import Csv

from .base import *  # noqa: F401,F403
from .base import ALLOWED_HOSTS, STORAGES, config

DEBUG = False
SECRET_KEY = config('SECRET_KEY')  # no default: the server refuses to start without it

render_host = config('RENDER_EXTERNAL_HOSTNAME', default='')
if render_host:
    ALLOWED_HOSTS = [*ALLOWED_HOSTS, render_host]
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='', cast=Csv())
if render_host:
    CSRF_TRUSTED_ORIGINS = [*CSRF_TRUSTED_ORIGINS, f'https://{render_host}']

# HTTPS everywhere. The host's proxy terminates TLS and sets X-Forwarded-Proto.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=True, cast=bool)
SECURE_REDIRECT_EXEMPT = [r'^healthz/$']
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
# Start HSTS at 1 hour; raise to 31536000 (1 year) once HTTPS is confirmed working.
SECURE_HSTS_SECONDS = config('SECURE_HSTS_SECONDS', default=3600, cast=int)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'

# Static files: compressed, cache-busted, served by WhiteNoise
STORAGES = {
    **STORAGES,
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}

# Uploaded files (payment proofs, profile pictures) on Cloudflare R2.
# A server's own disk is wiped on every deploy, so uploads must live elsewhere.
# The bucket stays private: files are shown through links that expire.
R2_BUCKET = config('R2_BUCKET', default='')
if R2_BUCKET:
    STORAGES['default'] = {
        'BACKEND': 'storages.backends.s3.S3Storage',
        'OPTIONS': {
            'bucket_name': R2_BUCKET,
            'endpoint_url': config('R2_ENDPOINT_URL'),
            'access_key': config('R2_ACCESS_KEY_ID'),
            'secret_key': config('R2_SECRET_ACCESS_KEY'),
            'region_name': 'auto',
            'signature_version': 's3v4',
            'default_acl': None,
            'querystring_auth': True,
            'querystring_expire': 600,
            'file_overwrite': False,
        },
    }

# Error tracking. No personal data is sent (Data Privacy Act).
SENTRY_DSN = config('SENTRY_DSN', default='')
if SENTRY_DSN:
    import sentry_sdk
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=config('SENTRY_ENVIRONMENT', default='production'),
        send_default_pii=False,
        traces_sample_rate=config('SENTRY_TRACES_SAMPLE_RATE', default=0.0, cast=float),
    )
