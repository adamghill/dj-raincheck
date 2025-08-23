from django.http import HttpResponse
from django.urls import path
from django.views.generic import View


class TestView(View):
    def get(self, request, *args, **kwargs):  # noqa: ARG002
        return HttpResponse()


urlpatterns = (path("", TestView.as_view()),)
