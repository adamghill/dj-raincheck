import pytest
from django.core.exceptions import ImproperlyConfigured

from dj_raincheck.decorators import raincheck


def test_missing_installed_app(settings):
    settings.INSTALLED_APPS = []

    with pytest.raises(ImproperlyConfigured, match="'dj_raincheck' must be in INSTALLED_APPS"):

        @raincheck
        def _():
            pass


def test_schedule(settings):
    @raincheck
    def func():
        pass

    assert hasattr(func, "schedule")
