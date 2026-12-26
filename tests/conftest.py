import pytest
from django.urls import path


@pytest.fixture
def set_view(settings):
    """Serve the given views at `/`, `/1/`, `/2/`, etc. for the length of a test."""

    def _set_view(*views):
        routes = [path("" if i == 0 else f"{i}/", view) for i, view in enumerate(views)]
        settings.ROOT_URLCONF = type("urls", (), {"urlpatterns": routes})

    return _set_view
