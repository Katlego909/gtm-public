import os

from django import template
from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def versioned_static(path):
    """`{% static %}` that also busts the browser cache while developing.

    The prebuilt Tailwind file changes whenever templates gain new classes, but
    runserver sends no Cache-Control, so a browser can keep serving a stale copy
    and the page renders without the new utilities. In DEBUG the file's mtime is
    appended as ?v=. Production is unchanged: the manifest storage already
    serves content-hashed filenames, so a query string would add nothing.
    """
    url = static(path)
    if settings.DEBUG:
        found = finders.find(path)
        if found:
            url += f"?v={int(os.path.getmtime(found))}"
    return url
