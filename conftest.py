import tempfile
from pathlib import Path

from django.conf import settings


def pytest_configure():
    settings.configure(
        INSTALLED_APPS=[
            "dj_raincheck",
        ],
        # A file, because Django never closes connections to an in-memory SQLite database
        DATABASES={
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": ":memory:",
                "TEST": {"NAME": str(Path(tempfile.mkdtemp()) / "test.sqlite3")},
            }
        },
        # Only used by Django 6.0+
        TASKS={"default": {"BACKEND": "dj_raincheck.backends.RaincheckBackend"}},
        TEMPLATES=[
            {
                "BACKEND": "django.template.backends.django.DjangoTemplates",
                "DIRS": ["tests"],
                "OPTIONS": {
                    "context_processors": [
                        "django.template.context_processors.request",
                        "django.contrib.messages.context_processors.messages",
                    ],
                },
            }
        ],
        ROOT_URLCONF="tests.urls",
    )
