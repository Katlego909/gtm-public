from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse

from gtm.models import (
    AssessmentSession,
    Category,
    Question,
    RecommendationBand,
    Response,
    ResultSnapshot,
    ToolRecommendation,
)


@override_settings(SECURE_SSL_REDIRECT=False)
class AssessmentReportViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="owner", email="owner@example.com", password="pass1234")
        self.other = user_model.objects.create_user(username="other", email="other@example.com", password="pass1234")

        band = RecommendationBand.objects.create(
            min_score=0, max_score=100, stage="Baseline", headline="Baseline stage", actions_markdown="- Keep improving",
        )
        categories = [Category.objects.create(name=n, weight=1.0) for n in ("Demand", "Conversion", "Delivery")]
        for cat in categories:
            ToolRecommendation.objects.create(category=cat, keyword="optimize", description="Generic", tools="Docs")

        self.session = AssessmentSession.objects.create(
            owner_client_id="test-client", user=self.user, company_name="Report Co", industry="SaaS", is_completed=True,
        )
        Question.objects.bulk_create([
            Question(
                id_code=f"Q{i + 1}", category=categories[i % 3], text=f"How do you optimize step {i + 1}?",
                weight=1.0, diagnostic_note="Optimize process",
            )
            for i in range(36)
        ])
        Response.objects.bulk_create([
            Response(session=self.session, question=q, score=3, ai_insight="")
            for q in Question.objects.filter(id_code__startswith="Q")
        ])
        # Playbook already present so the request does not start AI generation.
        ResultSnapshot.objects.create(
            session=self.session, overall=60.0, band=band, band_stage=band.stage, band_headline=band.headline,
            category_breakdown=[{"category": "Demand", "avg": 3.0}], radar_labels=["Demand"], radar_values=[3.0],
            ai_playbook="Ready",
        )
        self.url = reverse("assessment_report", args=[self.session.uuid])

    def test_owner_gets_full_dashboard_page(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/assessment_report.html")
        self.assertContains(response, 'id="main-content"')
        self.assertContains(response, 'id="next-moves"')
        self.assertContains(response, "Report Co")

    def test_htmx_request_gets_only_the_content_partial(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, HTTP_HX_REQUEST="true")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/partials/assessment_report_content.html")
        self.assertTemplateNotUsed(response, "dashboard/assessment_report.html")
        self.assertContains(response, 'id="next-moves"')
        self.assertEqual(response["Vary"].count("HX-Request"), 1)

    def test_other_users_are_denied(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_anonymous_users_are_sent_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
