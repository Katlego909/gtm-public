from django.shortcuts import render, redirect, get_object_or_404
from ..models import Response, ResultSnapshot
from django.utils.safestring import mark_safe
from gtm.utils_markdown import render_markdown
from django.http import HttpResponse
from .. import utils_locks
from ..utils_async import run_in_background
from ..utils_pdf import render_gtm_report_pdf_response
from ..ai_services import _normalize_ai_playbook_markdown, ENRICHMENT_UNAVAILABLE
from ..services import (
    _kickoff_playbook_generation,
    safe_get_session_or_403,
    _format_band_actions_markdown,
    _compute_scores,
    _band_for_score,
    autopopulate_action_items,
)


def playbook_status(request, session_id):
    """Checks if AI playbook is ready. Returns button partials for polling."""
    # Access control: ensure user owns or is in session's workspace
    session, is_authorized = safe_get_session_or_403(request, session_id)
    if not is_authorized:
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden("Access denied to this session.")
    snap = getattr(session, "snapshot", None) or ResultSnapshot.objects.filter(session=session).first()

    if snap and (snap.ai_playbook or "").strip():
        # Playbook is ready! Return the actual button to view it.
        return render(request, "gtm/partials/playbook_ready_button.html", {"session": session})

    snap_status = getattr(snap, "ai_playbook_status", "pending") if snap else "pending"

    if snap_status == "failed":
        # Generation failed — stop polling
        return render(request, "gtm/partials/playbook_failed_button.html", {"session": session})

    if snap_status == "no_credits":
        # Out of AI credits for this period — stop polling, distinct from "failed"
        return render(request, "gtm/partials/playbook_limit_reached_button.html", {"session": session})

    if snap and snap_status == "pending":
        # Only kick if not already generating
        _kickoff_playbook_generation(snap, session_id=session.uuid)

    # Still generating. Return the loading state.
    return render(request, "gtm/partials/playbook_loading_button.html", {"session": session})




def next_moves_content(request, session_id):
    """HTMX polling endpoint for the Recommended Next Moves section on the results page."""
    session, is_authorized = safe_get_session_or_403(request, session_id)
    if not is_authorized:
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden("Access denied.")

    snap = getattr(session, "snapshot", None) or ResultSnapshot.objects.filter(session=session).first()
    band = getattr(session, "band", None) or (snap.band if snap and snap.band_id else None)
    band_actions_html = _format_band_actions_markdown(getattr(band, "actions_markdown", "") if band else "")

    playbook_raw = (snap.ai_playbook or "").strip() if snap else ""
    is_generic_fallback = playbook_raw.startswith("No AI-generated playbook available yet.")
    snap_status = getattr(snap, "ai_playbook_status", "pending") if snap else "pending"

    ai_playbook_html = ""
    if snap and playbook_raw and not is_generic_fallback:
        src = _normalize_ai_playbook_markdown(snap.ai_playbook)
        ai_playbook_html = mark_safe(render_markdown(src, extensions=["extra", "sane_lists"]))

    from django.urls import reverse as _reverse
    poll_url = _reverse("gtm:next_moves_content", kwargs={"session_id": session.uuid})
    enrichment_url = _reverse("gtm:enrichment_status", kwargs={"session_id": session.uuid})

    if ai_playbook_html:
        # Seed the task list once the playbook text exists (no-op if tasks already exist).
        from ..scoring_engine import build_recommendation_context
        q_scores = {
            r.question.id_code: r.score
            for r in Response.objects.filter(session=session).select_related("question")
        }
        autopopulate_action_items(session, build_recommendation_context(q_scores) if q_scores else {}, snap)

    return render(request, "gtm/partials/next_moves_content.html", {
        "ai_playbook_html": ai_playbook_html,
        "band_actions_html": band_actions_html,
        "failed": snap_status == "failed" or is_generic_fallback,
        "limit_reached": snap_status == "no_credits",
        "poll_url": poll_url,
        "enrichment_url": enrichment_url,
        "company_name": session.company_name or "your company",
    })


def enrichment_status(request, session_id):
    """HTMX polling endpoint: triggers and returns financial + competitor sections."""
    session, is_authorized = safe_get_session_or_403(request, session_id)
    if not is_authorized:
        return HttpResponse("")

    snap = getattr(session, "snapshot", None) or ResultSnapshot.objects.filter(session=session).first()
    if not snap:
        return HttpResponse("")

    if not snap.ai_financial_summary or not snap.ai_competitor_analysis:
        # Debounce: HTMX polls this endpoint every few seconds. generate_enrichment_
        # sections holds its own lock, but this spawn guard stops us creating a fresh
        # thread on every poll while one is already in flight.
        # DB-backed cooldown (gtm/utils_locks.py) so it holds across workers.
        spawn_guard = f"gtm:ai:enrichment:{snap.id}:spawn"
        if utils_locks.acquire(spawn_guard, 120):
            from ..ai_services import generate_enrichment_sections

            def _run(snap_id):
                from ..models import ResultSnapshot as RS
                generate_enrichment_sections(RS.objects.get(id=snap_id))

            run_in_background(_run, snap.id, name="enrichment_sections")

    from ..ai_services import ENRICHMENT_NO_CREDITS

    fin_html = comp_html = ""
    fin_failed = (snap.ai_financial_summary == ENRICHMENT_UNAVAILABLE)
    comp_failed = (snap.ai_competitor_analysis == ENRICHMENT_UNAVAILABLE)
    fin_no_credits = (snap.ai_financial_summary == ENRICHMENT_NO_CREDITS)
    comp_no_credits = (snap.ai_competitor_analysis == ENRICHMENT_NO_CREDITS)

    if snap.ai_financial_summary and not fin_failed and not fin_no_credits:
        fin_html = mark_safe(render_markdown(_normalize_ai_playbook_markdown(snap.ai_financial_summary), extensions=["extra", "sane_lists"]))
    if snap.ai_competitor_analysis and not comp_failed and not comp_no_credits:
        comp_html = mark_safe(render_markdown(_normalize_ai_playbook_markdown(snap.ai_competitor_analysis), extensions=["extra", "sane_lists"]))

    # still_loading is True only while fields are genuinely empty (never attempted).
    # A sentinel value counts as "done" so the HTMX poll stops.
    still_loading = not (snap.ai_financial_summary and snap.ai_competitor_analysis)

    return render(request, "gtm/partials/enrichment_sections.html", {
        "session": session,
        "fin_html": fin_html,
        "comp_html": comp_html,
        "fin_failed": fin_failed,
        "comp_failed": comp_failed,
        "fin_no_credits": fin_no_credits,
        "comp_no_credits": comp_no_credits,
        "still_loading": still_loading,
    })





def insight_status(request, session_id, response_id):
    """Return only one insight block so the results page updates without full-page refresh."""
    # Access control: ensure user owns or is in session's workspace
    session, is_authorized = safe_get_session_or_403(request, session_id)
    if not is_authorized:
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden("Access denied to this session.")

    # Freshly fetched, so ai_insight/ai_insight_status are current -- no
    # separate refresh_from_db round trip needed.
    response = get_object_or_404(Response.objects.select_related("question"), pk=response_id, session=session)

    if not (response.ai_insight or "").strip():
        status = getattr(response, 'ai_insight_status', 'pending')

        # "generating" only counts as in-flight while its lock is actually
        # held -- if the lock expired/released, the generating thread must
        # have died before releasing it, so treat this like "pending" and
        # retry instead of polling a stuck status forever.
        from ..ai_services import _lock_is_held
        stuck_generating = status == "generating" and not _lock_is_held(f"gtm:ai:diagnostic:{response.id}:lock")

        if status == "pending" or stuck_generating:
            from ..ai_credits import resolve_account_for_session, can_spend
            if not can_spend(account=resolve_account_for_session(session)).allowed:
                response.ai_insight_status = "no_credits"
                response.save(update_fields=["ai_insight_status"])
            else:
                # Only spawn a thread if generation hasn't started yet
                def gen_diagnostic_async(resp_id):
                    from ..models import Response
                    from ..ai_services import generate_diagnostic_insight
                    r = Response.objects.select_related("question", "session__snapshot").get(id=resp_id)
                    generate_diagnostic_insight(r)

                # Debounce: the status stays "pending" until the thread starts
                # generating, and this poll fires every 3s per weak question.
                # Spawn at most one thread per response per 30s, across all
                # workers (DB-backed cooldown, gtm/utils_locks.py).
                if utils_locks.acquire(f"gtm:ai:insight_spawn:{response.id}", 30):
                    run_in_background(gen_diagnostic_async, response.id, name="diagnostic_insight_poll")
        # If status is "failed" or "no_credits", don't spawn another thread

    return render(request, "gtm/partials/insight_status.html", {
        "session": session,
        "response": response,
    })


def download_report_pdf(request, session_id):
    # Access control: ensure user owns or is in session's workspace
    session, is_authorized = safe_get_session_or_403(request, session_id)
    if not is_authorized:
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden("Access denied to this session.")
    
    cat_scores, overall = _compute_scores(session)
    band = _band_for_score(overall)
    return render_gtm_report_pdf_response(session=session, cat_scores=cat_scores, overall=overall, band=band)


def playbook(request, session_id):
    """The playbook now lives in the dashboard assessment report. Old links (emails, chat) land here."""
    from django.urls import reverse
    return redirect(reverse("assessment_report", kwargs={"session_id": session_id}) + "#next-moves", permanent=True)
