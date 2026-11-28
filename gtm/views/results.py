from django.shortcuts import redirect
from django.urls import reverse


def results(request, session_id):
    """The report lives in the dashboard now. Old links (emails, bookmarks) land here."""
    return redirect(reverse("assessment_report", kwargs={"session_id": session_id}), permanent=True)
