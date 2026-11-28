import re
import math
from django.db import transaction
from django.utils import timezone
from . import utils_locks
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe
from django.db.models import Sum, F
import markdown as md
from django.template.defaultfilters import linebreaksbr
from .utils_markdown import render_markdown

from .models import Category, Question, AssessmentSession, Response, RecommendationBand, ResultSnapshot
from .utils_logging import log_error
from .utils import transfer_firmographics_to_snapshot, _client_id
from .utils_async import run_in_background
from .ai_services import generate_playbook_with_gemini, _lock_is_held

def _expand_gtm_jargon(text: str) -> str:
    """Replace common GTM acronyms with plain-language expansions for non-specialist users."""
    expanded = text or ""
    replacements = {
        "ICP": "Ideal Customer Profile (ICP)",
        "SLA": "service-level agreement (SLA)",
        "CAC": "customer acquisition cost (CAC)",
        "QBR": "quarterly business review (QBR)",
        "TTV": "time to value (TTV)",
        "CRM": "customer relationship management system (CRM)",
    }
    for short, full in replacements.items():
        expanded = re.sub(rf"\b{re.escape(short)}\b", full, expanded)
    return expanded


def _build_question_guidance(question: Question) -> dict:
    """Create user-friendly guidance shown under each assessment question."""
    metadata = question.ai_metadata if isinstance(question.ai_metadata, dict) else {}
    evidence_type = (metadata.get("evidence_type") or "qualitative").lower()
    owner_role = (metadata.get("owner_role") or "team").lower()
    time_horizon = (metadata.get("time_horizon") or "current").lower()
    dimension = (metadata.get("dimension") or "").lower()
    q_text = (question.text or "").lower()

    evidence_hint_map = {
        "system-data": "Use system data: CRM, dashboards, or tracked metrics.",
        "quantitative": "Use recent numbers, not guesses.",
        "qualitative": "Use team knowledge and written process notes.",
    }
    role_hint_map = {
        "marketing": "Ask marketing or demand generation.",
        "sales": "Ask sales managers or reps.",
        "cs": "Ask customer success or account managers.",
        "revops": "Ask RevOps or data owners.",
        "founder": "Ask leadership for strategy context.",
    }

    horizon_hint_map = {
        "current": "Score your process as it is today.",
        "30d": "Use data from the last 30 days.",
        "90d": "Use data from the last 90 days.",
        "12m": "Use trend data from the last 12 months.",
    }

    quick_help = f"{horizon_hint_map.get(time_horizon, horizon_hint_map['current'])} Score what is true, not ideal."

    # Keep examples specific to the type of question so users can mirror the format.
    if "icp" in dimension or "ideal customer" in q_text:
        example_note = "We updated our ICP and now require industry, company size, and buyer role on each lead."
    elif "attribution" in dimension or "utm" in q_text or "source" in q_text:
        example_note = "Only 62% of leads have full source tags; paid social and referrals are often marked direct."
    elif "speed to lead" in dimension or "response" in q_text:
        example_note = "Median first response is 9 hours for web leads and 2 days for email leads; no SLA alerts yet."
    elif "qualification" in dimension or "qualif" in q_text:
        example_note = "Reps use different qualification rules; only budget and timeline are captured consistently."
    elif "pipeline" in dimension or "stage" in q_text:
        example_note = "Stage definitions are unclear, so opportunities move forward without clear exit rules."
    elif "win-loss" in dimension or "win" in q_text or "loss" in q_text:
        example_note = "Closed-lost reasons are mostly free text, so we cannot track top loss patterns clearly."
    elif "time to value" in dimension or "ttv" in q_text:
        example_note = "Time to first value averages 28 days and varies by segment because onboarding is inconsistent."
    elif "retention" in dimension or "renew" in q_text:
        example_note = "We review renewals quarterly, but churn reasons are not tracked by segment, so actions are reactive."
    elif "health" in dimension or "customer health" in q_text:
        example_note = "We do not have a formal health score; risk is identified manually from support tickets and low usage."
    elif "advocacy" in dimension or "testimonial" in q_text or "review" in q_text:
        example_note = "We request testimonials informally, so only a few quotes were captured last quarter."
    else:
        example_note = "Our process exists but is inconsistent across teams, and this metric is not reviewed regularly."

    return {
        "plain_question": _expand_gtm_jargon(question.text),
        "quick_help": quick_help,
        "why_this_matters": _expand_gtm_jargon(question.diagnostic_note) or "This shows where execution is blocking growth.",
        "how_to_answer": evidence_hint_map.get(evidence_type, evidence_hint_map["qualitative"]),
        "who_to_ask": role_hint_map.get(owner_role, "Ask the teammate closest to this process."),
        "example_note": example_note,
    }


def _kickoff_playbook_generation(snapshot, session_id=None, account=None):
    """Kick off non-blocking playbook generation once, guarded against rapid duplicate starts.

    `account` lets a caller that already resolved the session's
    AICreditAccount (e.g. the results view, which also needs it for the
    batch-insight check) pass it in and avoid a second get_or_create query;
    resolved internally when omitted."""
    if not snapshot:
        return False
    if (snapshot.ai_playbook or "").strip():
        return False

    # Skip if done or failed. "generating" only counts as in-flight while
    # its lock is actually held -- if the lock has expired/released, the
    # thread that set it must have died before reaching its finally block,
    # so fall through and retry instead of staying stuck forever.
    snap_status = getattr(snapshot, "ai_playbook_status", "pending")
    if snap_status in ("done", "failed"):
        return False
    if snap_status == "generating" and _lock_is_held(f"gtm:ai:playbook:{snapshot.id}:lock"):
        return False

    # Check credits BEFORE spawning the thread -- "no_credits" is
    # deliberately not added to the skip-list above, so a later kickoff
    # attempt (e.g. the user revisiting the results page after the period
    # resets) naturally retries instead of getting stuck forever like a
    # genuine "failed" status would.
    from .ai_credits import resolve_account_for_session, can_spend
    if account is None:
        account = resolve_account_for_session(snapshot.session)
    if not can_spend(account=account).allowed:
        snapshot.ai_playbook_status = "no_credits"
        snapshot.save(update_fields=["ai_playbook_status"])
        return False

    kickoff_key = f"gtm:playbook:kickoff:{snapshot.id}"
    # Throttle kickoff frequency across concurrent polling requests. A DB-backed
    # cooldown (never released, expires after 20s), not cache.add: the cache is
    # per-process, so it can't throttle polls that land on other workers.
    if not utils_locks.acquire(kickoff_key, 20):
        return False

    def generate_async(snapshot_id):
        fresh_snapshot = ResultSnapshot.objects.filter(id=snapshot_id).first()
        if not fresh_snapshot or (fresh_snapshot.ai_playbook or "").strip():
            return
        generate_playbook_with_gemini(fresh_snapshot)

    run_in_background(generate_async, snapshot.id, name=f"playbook_generation:{session_id}")
    return True


def _log_access_denied(request, reason, session_id=None, details=None):
    """Log denied access attempts for audit trail."""
    user = request.user.username if request.user.is_authenticated else "anonymous"
    client_id = _client_id(request)
    log_details = {
        "reason": reason,
        "user": user,
        "client_id": client_id,
        "session_id": str(session_id) if session_id else None,
        **(details or {})
    }
    log_error("Access Denied", Exception(reason), log_details)


def safe_get_session_or_403(request, session_id):
    """
    Safely retrieve a session with comprehensive ownership & workspace checks.
    - Only authenticated users are allowed.
    - Authenticated users can access owned sessions.
    - Workspace members can access sessions in their workspace.
    
    Returns: (session, is_authorized)
    """
    from gtm.models_workspace import WorkspaceMembership
    
    try:
        session = AssessmentSession.objects.get(pk=session_id)
    except AssessmentSession.DoesNotExist:
        return None, False
    
    if not request.user.is_authenticated:
        _log_access_denied(request, "Anonymous access denied", session_id)
        return None, False
    
    # Authenticated user: check ownership first (always allowed). Compare ids:
    # `session.user == request.user` loads the owner row on every call, and
    # this runs on every status poll.
    if session.user_id is not None and session.user_id == request.user.id:
        return session, True
    
    # If session has a workspace, check if user is a member
    if session.workspace_id:
        if WorkspaceMembership.objects.filter(
            user=request.user,
            workspace_id=session.workspace_id,
            is_active=True
        ).exists():
            # User is a member and can access workspace sessions
            return session, True
        _log_access_denied(
            request,
            "User not in session's workspace",
            session_id,
            {"workspace_id": str(session.workspace_id)}
        )
        return None, False
    
    # No workspace: can only be accessed by owner
    _log_access_denied(request, "User is not the session owner", session_id)
    return None, False


def _format_band_actions_markdown(markdown_text):
    """
    Centralized markdown formatting for band actions.
    Applies consistent formatting rules across all views.
    """
    if not markdown_text:
        return ""
    
    # Replace heading keywords with bold markdown
    actions_md = markdown_text.replace("Action Plan:", "**Action Plan**")
    actions_md = actions_md.replace("Recommended Tools:", "**Recommended Tools**")
    
    # Force blank line before bullets for proper rendering
    actions_md = re.sub(r"\n-\s*", "\n\n• ", actions_md)
    
    # Clean up excessive newlines
    actions_md = re.sub(r"\n{3,}", "\n\n", actions_md).strip()
    
    # Render markdown to HTML
    try:
        return render_markdown(actions_md, extensions=["extra", "sane_lists"])
    except Exception:
        # Fallback to simple line break conversion
        return linebreaksbr(actions_md, autoescape=True)


# Company-stage → applicable pillars. Deliberately small: any stage not
# listed here (early_revenue, growth, scale, or "" for unset/legacy sessions)
# is unrestricted — all pillars apply, identical to pre-stage-feature behavior.
# Pillar names must match Category.name values loaded by load_gtm_defaults.py.
STAGE_CATEGORY_APPLICABILITY = {
    "idea": {"Demand"},
    "pre_revenue": {"Demand", "Conversion"},
}


def _applicable_categories(session=None):
    """Categories applicable to a session's company_stage, ordered by id.

    A pre-launch company can't meaningfully answer Conversion (pipeline,
    win-loss) or Delivery (retention, QBRs) questions, so those pillars —
    and their steps — are skipped entirely for early stages. `session=None`
    (or a blank/unrecognized company_stage) returns all categories, matching
    behavior from before this feature existed.
    """
    qs = Category.objects.all().order_by("id")
    if session is None:
        return qs
    stage = getattr(session, "company_stage", "") or ""
    names = STAGE_CATEGORY_APPLICABILITY.get(stage)
    return qs.filter(name__in=names) if names else qs


def _paginated_questions(session=None):
    """Return a list of steps, each = list[Question]. One category per step.

    When `session` is given, only pillars applicable to its company_stage
    are included (see `_applicable_categories`).
    """
    # Prefetch related questions to avoid N+1 queries when accessing cat.questions.all()
    categories = _applicable_categories(session).prefetch_related('questions')
    return [list(cat.questions.all().order_by("id"))
            for cat in categories]


def _category_step_map(session=None):
    """Map category id → step number (1-based) for deep-linking to the wizard."""
    return {cat.id: idx + 1 for idx, cat in enumerate(_applicable_categories(session))}


def _first_incomplete_step(session):
    steps = _paginated_questions(session)
    for idx, qs in enumerate(steps, start=1):
        answered = Response.objects.filter(session=session, question__in=qs).count()
        if answered < len(qs):
            return idx
    return max(1, len(steps))  # all answered → last step


def _compute_scores(session: AssessmentSession):
    # 1. Fetch all category weights and map to ID for overall calculation
    all_cats = Category.objects.all().order_by("id")
    cat_weight_map = {c.id: c.weight for c in all_cats}
    cat_name_map = {c.id: c.name for c in all_cats}

    # 2. Use a single efficient query to get category-level weighted scores
    #    (Groups responses by category and calculates the weighted average per group)
    category_results = list(
        Response.objects
        .filter(session=session)
        .values('question__category_id')
        .annotate(
            total_weighted_score=Sum(F('score') * F('question__weight')),
            total_weight=Sum('question__weight')
        )
        .order_by('question__category_id')
    )

    # Renormalize across only the categories that actually have responses,
    # not every category unconditionally. This is a no-op for any session
    # that answered every pillar (all categories are present either way),
    # but matters for company-stage-exempted pillars (or a genuinely
    # incomplete assessment): without it, an idea-stage company answering
    # only Demand would be capped at Demand's raw weight (40) instead of
    # being able to reach 100 on that pillar alone.
    answered_cat_ids = {row['question__category_id'] for row in category_results}
    total_w = sum(cat_weight_map[cid] for cid in answered_cat_ids if cid in cat_weight_map) or 1.0

    cat_scores = []
    overall = 0.0

    # Pre-populate with all categories (in case some have no responses)
    scores_by_id = {c.id: {"category": c, "avg": 0.0} for c in all_cats}

    for row in category_results:
        cat_id = row['question__category_id']
        num = row['total_weighted_score']
        den = row['total_weight']
        avg = num / den if den else 0.0
        
        # Update the structure with the calculated average and percentage
        scores_by_id[cat_id].update({"avg": avg, "pct": (avg / 5.0) * 100.0})
        
        # Calculate overall contribution
        weight = cat_weight_map.get(cat_id, 0)
        overall += (avg / 5.0) * (weight / total_w) * 100.0
        
    # Convert the map back to a list of scores
    cat_scores = list(scores_by_id.values())

    return cat_scores, overall


def _band_for_score(score):
    return RecommendationBand.objects.filter(min_score__lte=score, max_score__gte=score).first()


def _is_session_complete(session: AssessmentSession) -> bool:
    applicable_questions = Question.objects.filter(category__in=_applicable_categories(session))
    total_q = applicable_questions.count()
    if total_q == 0:
        return False
    answered_q = (Response.objects
                  .filter(session=session, question__in=applicable_questions)
                  .values("question_id").distinct().count())
    return answered_q == total_q


# AI content narrates specific priorities/scores -- if the underlying
# category breakdown changes (e.g. the user navigates back and edits an
# earlier answer), it's cleared here rather than left to silently narrate
# stale numbers. Existing kickoff/polling logic already treats an empty
# ai_playbook + "pending" status as "needs generation", so no other view
# code needs to change.
_AI_STALE_RESET_FIELDS = {
    "ai_playbook": "",
    "ai_playbook_status": "pending",
    "ai_risk_status": "",
    "ai_financial_summary": "",
    "ai_competitor_analysis": "",
}


def _save_snapshot(session, cat_scores, overall, band, labels, values):
    with transaction.atomic():
        new_breakdown = [
            {"category": c["category"].name, "avg": round(c["avg"], 2)}
            for c in cat_scores
        ]
        existing_breakdown = (
            ResultSnapshot.objects.filter(session=session)
            .values_list("category_breakdown", flat=True)
            .first()
        )
        defaults = {
            "overall": round(overall, 1),
            "band": band,
            "band_stage": (band.stage if band else ""),
            "band_headline": (band.headline if band else ""),
            "category_breakdown": new_breakdown,
            "radar_labels": labels,
            "radar_values": values,
        }
        if existing_breakdown is not None and existing_breakdown != new_breakdown:
            defaults.update(_AI_STALE_RESET_FIELDS)
        snap, created = ResultSnapshot.objects.update_or_create(
            session=session,
            defaults=defaults,
        )
        # Transfer firmographics using the helper
        transfer_firmographics_to_snapshot(session, snap)
        snap.save(update_fields=[
            "company_name", "industry", "website", "contact_name",
            "contact_email", "contact_role", "phone", "company_size",
            "revenue_range", "country", "crm", "company_stage", "utm_source",
            "utm_medium", "utm_campaign", "referrer"
        ]) # Save changes made by transfer_firmographics_to_snapshot
    return snap


def autopopulate_action_items(session, scoring_context, snap=None):
    """Seed the task list the first time a finished assessment is viewed.

    About 90% of tasks come from the AI playbook (Gemini extraction), 10% from
    the scoring engine's top quick_win. ActionItem.objects.create_deduped and
    the DB constraints in ActionItem.Meta are what guarantee no duplicate rows;
    the lock is only a cost-saving fast path so two racing requests do not both
    pay for a Gemini extraction call.
    """
    from datetime import timedelta
    from .ai_services import _acquire_lock, _release_lock, extract_tasks_from_playbook
    from .models import ActionItem

    if not scoring_context or session.actions.exists():
        return
    _autopop_lock_key = f"gtm:actionitem:autopopulate:{session.pk}:lock"
    if _acquire_lock(_autopop_lock_key, ttl_seconds=60):
        try:
            _playbook_text = (snap.ai_playbook or "").strip() if snap else ""
            _company = session.company_name or "your company"
            _patterns = scoring_context.get("patterns", [])
            _severity_days = {"Critical": 14, "High": 28, "Medium": 42}

            # Try 90%: extract ~4 tasks from AI playbook
            from .ai_credits import resolve_account_for_session
            _ai_tasks = extract_tasks_from_playbook(
                _playbook_text, _company, n=4, account=resolve_account_for_session(session)
            ) if _playbook_text else []

            if _ai_tasks:
                _default_due = timezone.now().date() + timedelta(days=21)
                for _t in _ai_tasks:
                    ActionItem.objects.create_deduped(session=session, note=_t, status="todo", due_date=_default_due)
                # 10%: first quick_win sentence from highest-severity pattern
                if _patterns:
                    _top_pat = _patterns[0]
                    _qw = (_top_pat.get("quick_win") or "").strip()
                    _first = re.split(r'(?<=[.!?])\s+', _qw)[0].strip() if _qw else ""
                    _due = timezone.now().date() + timedelta(days=_severity_days.get(_top_pat["severity"], 28))
                    _first_words = set(_first.lower().split()) if _first else set()
                    _too_similar = any(
                        len(_first_words & set(_t.lower().split())) / max(len(_first_words), 1) > 0.6
                        for _t in _ai_tasks
                    )
                    if _first and len(_first) <= 240 and not _too_similar:
                        ActionItem.objects.create_deduped(session=session, note=_first, status="todo", due_date=_due)
            else:
                # Fallback: all scoring engine quick_win sentences
                for _pat in _patterns:
                    _due = timezone.now().date() + timedelta(days=_severity_days.get(_pat["severity"], 28))
                    _qw = (_pat.get("quick_win") or "").strip()
                    for _s in [s.strip() for s in re.split(r'(?<=[.!?])\s+', _qw) if s.strip()]:
                        if len(_s) <= 240:
                            ActionItem.objects.create_deduped(session=session, note=_s, status="todo", due_date=_due)
        finally:
            _release_lock(_autopop_lock_key)


def assessment_history_rows(user):
    """One row per assessment the user owns, newest first, with score and band for completed ones."""
    from .models import AssessmentSession

    qs = AssessmentSession.objects.filter(user=user).order_by("-created_at")

    # Use select_related to minimize queries
    qs = qs.select_related('snapshot__band')

    rows = []
    sessions_needing_score_computation = []

    for s in qs:
        snap = getattr(s, 'snapshot', None)
        if snap:
            overall = snap.overall
            band = snap.band
        elif s.is_completed:
            sessions_needing_score_computation.append(s)
            overall = None # Will be computed later
            band = None # Will be computed later
        else:
            overall = None
            band = None

        rows.append({"session": s, "overall": (round(overall,1) if overall is not None else None), "band": band})

    # Batch prefetch responses for sessions needing score computation
    if sessions_needing_score_computation:
        session_ids_needing_comp = [s.uuid for s in sessions_needing_score_computation]
        # Prefetch all responses and their related questions and categories
        responses_qs = Response.objects.filter(
            session_id__in=session_ids_needing_comp
        ).select_related('question__category')

        # Organize responses by session for efficient lookup
        responses_by_session = {}
        for r in responses_qs:
            responses_by_session.setdefault(r.session_id, []).append(r)

        # Re-iterate through rows to fill in computed scores and bands
        for row in rows:
            s = row['session']
            if s.is_completed and not getattr(s, 'snapshot', None):
                # Now _compute_scores can use the prefetched responses
                # Note: _compute_scores needs to be adapted to accept preloaded responses
                # or ensure its internal queries don't hit DB if data is already there.
                # For now, we assume _compute_scores is efficient enough per session given prefetched data.
                # A more thorough change would modify _compute_scores to take `responses_qs` directly.
                cat_scores, overall = _compute_scores(s) # This will still query categories, but responses are prefetched
                band = _band_for_score(overall)
                row['overall'] = round(overall, 1) if overall is not None else None
                row['band'] = band

    return rows
