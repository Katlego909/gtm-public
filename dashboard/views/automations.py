"""Automations panel: see what keeps running in this workspace, create a
rule, and pause, resume, or delete it. Only people who can approve agent
plans can change an automation, since agents create them through approved
plans."""

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods, require_POST

from dashboard.forms import AutomationForm
from gtm.automations import AutomationError, create_automation, describe
from gtm.models import Automation
from gtm.models_workspace import Workspace, WorkspaceMembership

from .helpers import render_in_modal

PANEL = "dashboard/partials/automations_panel.html"


def _workspace_and_membership(request):
    workspace_id = request.GET.get("workspace") or request.POST.get("workspace") or request.session.get("current_workspace_id")
    workspace = Workspace.objects.filter(id=workspace_id).first() if workspace_id else None
    membership = (
        WorkspaceMembership.objects.filter(user=request.user, workspace=workspace, is_active=True).first()
        if workspace else None
    )
    if membership is None:
        raise Http404
    return workspace, membership


def _panel_context(workspace, membership, error=""):
    automations = list(
        Automation.objects.filter(workspace=workspace).select_related("created_by_run", "approved_by").prefetch_related("runs")
    )
    rows = [{"a": a, "summary": describe(a), "last_run": next(iter(a.runs.all()), None)} for a in automations]
    return {
        "workspace": workspace,
        "rows": rows,
        "can_manage": membership.can_approve_agent_runs,
        "error": error,
    }


def _render(request, workspace, membership, error=""):
    return render(request, PANEL, _panel_context(workspace, membership, error))


@login_required
def automations_panel(request):
    workspace, membership = _workspace_and_membership(request)
    return _render(request, workspace, membership)


@login_required
@require_POST
def automation_toggle(request, automation_id):
    workspace, membership = _workspace_and_membership(request)
    automation = get_object_or_404(Automation, pk=automation_id, workspace=workspace)
    if not membership.can_approve_agent_runs:
        return _render(request, workspace, membership, error="You don't have permission to change automations.")
    automation.is_active = not automation.is_active
    automation.save(update_fields=["is_active"])
    return _render(request, workspace, membership)


@login_required
@require_POST
def automation_delete(request, automation_id):
    workspace, membership = _workspace_and_membership(request)
    automation = get_object_or_404(Automation, pk=automation_id, workspace=workspace)
    if not membership.can_approve_agent_runs:
        return _render(request, workspace, membership, error="You don't have permission to delete automations.")
    automation.delete()
    return _render(request, workspace, membership)


@login_required
@require_http_methods(["GET", "POST"])
def automation_create(request):
    """The New automation form. Responses go back into the modal
    (render_in_modal), so a validation error shows without closing it."""
    workspace, membership = _workspace_and_membership(request)
    if not membership.can_approve_agent_runs:
        return render_in_modal(request, PANEL, _panel_context(
            workspace, membership, error="You don't have permission to create automations.",
        ))

    if request.method == "POST":
        form = AutomationForm(request.POST, workspace=workspace)
        if form.is_valid():
            data = form.cleaned_data
            try:
                create_automation(
                    workspace=workspace, name=data["name"], trigger=data["trigger"], frequency=data["frequency"],
                    action=data["action"], config=form.build_config(),
                    created_by=request.user, approved_by=request.user,
                )
            except AutomationError as e:  # validate() already passed; a race, e.g. a deleted gap
                form.add_error(None, str(e))
            else:
                return render_in_modal(request, PANEL, _panel_context(workspace, membership))
    else:
        form = AutomationForm(workspace=workspace)
    return render_in_modal(request, "dashboard/partials/automation_form.html", {"workspace": workspace, "form": form})
