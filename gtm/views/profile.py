from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse


def history(request):
    """Assessments live in the dashboard now. Old links land here."""
    return redirect(reverse("assessment_list"), permanent=True)


def profile(request):
    """The profile lives in the dashboard now. Old links land here."""
    return redirect(reverse("profile"), permanent=True)


def logout_view(request):
    """Logout user and redirect to landing page"""
    logout(request)
    messages.success(request, "You have been successfully logged out.")
    return redirect("gtm:landing")
