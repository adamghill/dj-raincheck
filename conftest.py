from django.conf import settings


def pytest_configure():
    settings.configure(
        INSTALLED_APPS=[
            "dj_raincheck",
        ],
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
