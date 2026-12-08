# arrosage_project/settings_production.py
"""Configuration dédiée au déploiement en production (HTTPS)."""

from .settings import *  # noqa: F401, F403

DEBUG = False

# Sécurité HTTPS / Cookies (indispensable pour la géolocalisation navigateur)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# En-têtes de sécurité HTTP
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
