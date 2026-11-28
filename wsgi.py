"""Production WSGI entrypoint for Gunicorn (use --workers 1 --threads 8 so APScheduler runs once)."""

from app import app as application, init_app

init_app()
