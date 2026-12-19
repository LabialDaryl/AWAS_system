"""
Settings shared by every environment. dev.py and prod.py import this file and
add what differs (DEBUG, SECRET_KEY, security headers, file storage).
"""

from pathlib import Path
from decouple import config, Csv
import os

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost,127.0.0.1', cast=Csv())

# Application definition
INSTALLED_APPS = [
    'jazzmin',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',  # used by the payment proof pages
    
    # Third-party apps
    'crispy_forms',
    'crispy_bootstrap5',
    'widget_tweaks',
    
    # Local apps
    'accounts.apps.AccountsConfig',
    'billing.apps.BillingConfig',
    'payments.apps.PaymentsConfig',
    'complaints.apps.ComplaintsConfig',
    'core.apps.CoreConfig',
    
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'awas_project.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.media',
                'core.context_processors.notifications',
                'core.context_processors.site',
            ],
        },
    },
]

WSGI_APPLICATION = 'awas_project.wsgi.application'

# Database
# DATABASE_URL (used by hosting providers) wins; otherwise DB_ENGINE picks
# PostgreSQL (default) or SQLite, with DB_* values from .env.
DATABASE_URL = config('DATABASE_URL', default='')
DB_ENGINE = config('DB_ENGINE', default='postgresql')

if DATABASE_URL:
    import dj_database_url
    DATABASES = {'default': dj_database_url.parse(DATABASE_URL, conn_max_age=600, conn_health_checks=True)}
elif DB_ENGINE == 'sqlite3':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': config('DB_NAME', default='awas_db'),
            'USER': config('DB_USER', default='postgres'),
            'PASSWORD': config('DB_PASSWORD', default=''),
            'HOST': config('DB_HOST', default='localhost'),
            'PORT': config('DB_PORT', default='5432'),
        }
    }

# Custom User Model
AUTH_USER_MODEL = 'accounts.User'

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Manila'
USE_I18N = True
USE_TZ = True

# Static and Media Files
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')

STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}

MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Crispy Forms
CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"

# Login/Logout URLs
LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'core:home'
LOGOUT_REDIRECT_URL = 'core:landing'

# Session & Cookie Security
SESSION_COOKIE_HTTPONLY = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_AGE = config('SESSION_COOKIE_AGE', default=43200, cast=int)  # 12 hours
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'

# Logging: everything at INFO and above goes to the console (hosting logs pick it up)
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': config('LOG_LEVEL', default='INFO')},
    'loggers': {'django.db.backends': {'level': 'WARNING'}},
}


# Email Configuration
EMAIL_BACKEND = config('EMAIL_BACKEND', default='django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = config('EMAIL_HOST', default='smtp.gmail.com')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='AWAS Water Service <no-reply@localhost>')

# Public address of the site, used for links in SMS and email (no trailing slash)
SITE_URL = config('SITE_URL', default='http://localhost:8000').rstrip('/')

# Payment Gateway Settings
GCASH_API_KEY = config('GCASH_API_KEY', default='')
GCASH_API_SECRET = config('GCASH_API_SECRET', default='')
GCASH_MERCHANT_ID = config('GCASH_MERCHANT_ID', default='')
GCASH_SANDBOX = config('GCASH_SANDBOX', default=True, cast=bool)

# Water Billing Settings
PUROK_CHOICES = [(i, f'Purok {i}') for i in range(1, 9)]
CONNECTION_TYPE_CHOICES = [
    ('residential', 'Residential'),
    ('commercial', 'Commercial'),
]

MINIMUM_CUBIC_METERS = config('MINIMUM_CUBIC_METERS', default=10, cast=int)
RATE_PER_CUBIC_METER = config('RATE_PER_CUBIC_METER', default=15.00, cast=float)
MINIMUM_CHARGE = config('MINIMUM_CHARGE', default=150.00, cast=float)

# Public details shown on every page (header, footer, contact page).
# Leave a value empty to hide it. SEAL_IMAGE is a static file path, e.g. images/seal.png
BARANGAY_NAME = config('BARANGAY_NAME', default='Barangay Adlay')
OFFICE_ADDRESS = config('OFFICE_ADDRESS', default='Barangay Hall, Barangay Adlay, Carrascal, Surigao del Sur')
OFFICE_HOURS = config('OFFICE_HOURS', default='Monday to Friday, 8 AM to 5 PM')
OFFICE_PHONE = config('OFFICE_PHONE', default='')
OFFICE_EMAIL = config('OFFICE_EMAIL', default='')
SEAL_IMAGE = config('SEAL_IMAGE', default='')

# The barangay's GCash account that customers pay into. Shown on the payment page.
# Leave the number empty to show only the QR code.
GCASH_ACCOUNT_NAME = config('GCASH_ACCOUNT_NAME', default='')
GCASH_NUMBER = config('GCASH_NUMBER', default='')
GCASH_QR_IMAGE = config('GCASH_QR_IMAGE', default='images/gcash.jpg')

# SMS (Semaphore). Leave SMS_PROVIDER=console to only log messages.
SMS_PROVIDER = config('SMS_PROVIDER', default='console')
SEMAPHORE_API_KEY = config('SEMAPHORE_API_KEY', default='')
SEMAPHORE_SENDER_NAME = config('SEMAPHORE_SENDER_NAME', default='')

# Notification settings for the UI
NOTIFICATION_DAYS_BEFORE_DUE = config('NOTIFICATION_DAYS_BEFORE_DUE', default=5, cast=int)
NOTIFICATION_DAYS_BEFORE_DISCONNECTION = config('NOTIFICATION_DAYS_BEFORE_DISCONNECTION', default=1, cast=int)

# Messages Framework
from django.contrib.messages import constants as messages
MESSAGE_TAGS = {
    messages.DEBUG: 'debug',
    messages.INFO: 'info',
    messages.SUCCESS: 'success',
    messages.WARNING: 'warning',
    messages.ERROR: 'danger',
}

# Jazzmin Admin Theme Settings
JAZZMIN_SETTINGS = {
    "site_title": "AWAS Admin",
    "site_header": "AWAS Admin",
    "welcome_sign": "Welcome to AWAS Admin Panel",

    # Base (light) theme – keep using light as default
    "theme": "flatly",

    # UI/UX
    "navigation_expanded": True,

    # Load our custom assets for theme toggle and dark mode
    # For this Jazzmin version, these must be strings (not lists)
    "custom_css": "css/admin-theme.css",
    "custom_js": "js/admin-theme-toggle.js",
}

# Jazzmin UI Tweaks (colors and layout)
JAZZMIN_UI_TWEAKS = {
    # Light theme baseline ("light" is not a Jazzmin theme; it always fell back to "default")
    "theme": "default",

    # Top bar (navbar) – light with info/blue tone
    "navbar": "navbar-white navbar-light",

    # Sidebar – light with info accent (blue-ish)
    "sidebar": "sidebar-light-info",
    "sidebar_fixed": True,
    "sidebar_unfold_hover": True,
    "sidebar_nav_child_indent": True,

    # Accent color (closest to aqua using Bootstrap's info)
    "accent": "info",

    # Typography
    "body_small_text": False,
    "footer_small_text": False,

    # Sticky action bar in change forms
    "actions_sticky_top": True,
}
