# Split verbatim from the former monolithic gtm/views.py. Shared imports live
# in each module's header; shared helpers in gtm/views/helpers.py.
from django.shortcuts import redirect
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.shortcuts import redirect

from .helpers import require_session_ownership

@require_POST
@require_session_ownership
def cancel_assessment(request, session, session_id):
    """Cancel an in-progress assessment and remove it from history."""
    if session.is_completed:
        messages.warning(request, "Completed assessments cannot be canceled.")
        return redirect("assessment_list")

    company_label = session.company_name or "this assessment"
    session.delete()
    messages.success(request, f"Canceled {company_label}.")
    return redirect("assessment_list")


@require_POST
@require_session_ownership
def delete_assessment(request, session, session_id):
    """Permanently delete a completed assessment and its results."""
    if not session.is_completed:
        messages.warning(request, "Use Cancel to remove an in-progress assessment.")
        return redirect("assessment_list")

    company_label = session.company_name or "this assessment"
    session.delete()
    messages.success(request, f"Deleted {company_label}.")
    return redirect("assessment_list")






# ================================================================
# AI CHAT ASSISTANT
# ================================================================


