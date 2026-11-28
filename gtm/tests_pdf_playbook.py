"""The report PDF must not pass off stock actions as the AI playbook."""
from io import BytesIO

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse
from pypdf import PdfReader

from gtm.models import AssessmentSession, RecommendationBand, ResultSnapshot


def _pdf_text(response):
    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(response.content)).pages)


@override_settings(SECURE_SSL_REDIRECT=False)
class PlaybookPdfTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="pdfuser", email="pdf@example.com", password="pass1234")
        self.client.force_login(self.user)
        self.session = AssessmentSession.objects.create(
            owner_client_id="c", user=self.user, company_name="Pdf Co", is_completed=True,
        )
        RecommendationBand.objects.create(
            min_score=0, max_score=100, stage="Baseline", headline="Baseline", actions_markdown="- Keep improving",
        )
        self.url = reverse("gtm:download", args=[self.session.uuid])

    def _snapshot(self, playbook, status):
        return ResultSnapshot.objects.create(
            session=self.session, overall=55.0, category_breakdown=[], ai_playbook=playbook, ai_playbook_status=status,
        )

    def test_waits_for_a_playbook_that_is_still_being_written(self):
        self._snapshot("", "generating")
        response = self.client.get(self.url)
        self.assertRedirects(
            response, reverse("assessment_report", args=[self.session.uuid]), fetch_redirect_response=False
        )

    def test_failed_playbook_is_labelled_honestly_and_has_no_empty_week_table(self):
        self._snapshot("", "failed")
        response = self.client.get(self.url)
        self.assertEqual(response["Content-Type"], "application/pdf")
        text = _pdf_text(response)
        self.assertIn("Recommended Actions for Your Score", text)
        self.assertIn("AI playbook was not available", text)
        self.assertNotIn("AI-Generated GTM Playbook", text)
        self.assertNotIn("30-Day Implementation Framework", text)

    def test_real_playbook_is_shown_with_its_week_table(self):
        self._snapshot("## Priority 1: Fix onboarding (Delivery)\n- Do the thing\n- Do another thing", "done")
        text = _pdf_text(self.client.get(self.url))
        self.assertIn("AI-Generated GTM Playbook", text)
        self.assertIn("30-Day Implementation Framework", text)
        self.assertIn("Fix onboarding", text)
