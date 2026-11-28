from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django.views.decorators.http import require_GET
from django.views.decorators.vary import vary_on_headers

from gtm.report import build_report_context
from gtm.services import assessment_history_rows, safe_get_session_or_403


@vary_on_headers('HX-Request')
@login_required
@require_GET
def assessment_report(request, session_id):
    """One assessment's full report (score, patterns, playbook, next steps) inside the dashboard shell."""
    session, is_authorized = safe_get_session_or_403(request, session_id)
    if not is_authorized:
        return HttpResponseForbidden("Access denied to this session.")

    # Attach the session to the current workspace if it has none yet.
    if getattr(request, 'workspace', None) and not session.workspace:
        session.workspace = request.workspace
        session.save(update_fields=['workspace'])

    context = build_report_context(session)
    template = (
        'dashboard/partials/assessment_report_content.html'
        if request.htmx
        else 'dashboard/assessment_report.html'
    )
    return render(request, template, context)


@vary_on_headers('HX-Request')
@login_required
@require_GET
def assessment_list(request):
    """Every assessment the user has run, with links to the report, the PDF and delete."""
    context = {'rows': assessment_history_rows(request.user), 'page_title': 'Assessments'}
    template = (
        'dashboard/partials/assessment_list_content.html'
        if request.htmx
        else 'dashboard/assessment_list.html'
    )
    return render(request, template, context)
