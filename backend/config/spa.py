"""Serve the trusted, read-only Vue distribution on the same origin as Django."""

from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.http import FileResponse, Http404
from django.urls import path, re_path
from django.views.decorators.http import require_safe


def spa_patterns(directory):
    root = Path(directory)
    if not root.is_absolute() or not (root / "index.html").is_file():
        raise ImproperlyConfigured("AQ_SPA_DIST must be an absolute path to the built frontend")

    @require_safe
    def page(request):
        if not request.accepts("text/html"):
            raise Http404
        return FileResponse((root / "index.html").open("rb"), headers={"Cache-Control": "no-cache"})

    @require_safe
    def asset(request, filename):
        file = (root / filename).resolve()
        if not file.is_relative_to(root.resolve()) or not file.is_file():
            raise Http404
        return FileResponse(file.open("rb"))

    return [
        path("", page),
        re_path(r"^(?:app(?:/.*)?|(?:city|analysis|quality)/?)$", page),
        re_path(r"^(?P<filename>assets/[A-Za-z0-9_.-]+|mark\.svg)$", asset),
    ]
