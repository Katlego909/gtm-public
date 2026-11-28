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

    def test_report_actions_sit_at_the_top_not_the_bottom(self):
        self.client.force_login(self.user)
        html = self.client.get(self.url).content.decode()
        for label in ("Download PDF", "View tasks", "Review answers"):
            self.assertEqual(html.count(label), 1, label)
            self.assertLess(html.index(label), html.index("Overall GTM Score"), label)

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


@override_settings(SECURE_SSL_REDIRECT=False)
class AssessmentListViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="lister", email="l@example.com", password="pass1234")
        self.other = user_model.objects.create_user(username="someone", email="s@example.com", password="pass1234")
        self.done = AssessmentSession.objects.create(
            owner_client_id="c1", user=self.user, company_name="Finished Co", is_completed=True,
        )
        self.open = AssessmentSession.objects.create(
            owner_client_id="c2", user=self.user, company_name="Unfinished Co", is_completed=False, current_step=2,
        )
        AssessmentSession.objects.create(owner_client_id="c3", user=self.other, company_name="Someone Else Ltd", is_completed=True)
        self.url = reverse("assessment_list")

    def test_lists_only_my_assessments_with_the_right_actions(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/assessment_list.html")
        self.assertContains(response, "Finished Co")
        self.assertContains(response, "Unfinished Co")
        self.assertNotContains(response, "Someone Else Ltd")
        self.assertContains(response, reverse("assessment_report", args=[self.done.uuid]))
        self.assertContains(response, reverse("gtm:resume", args=[self.open.uuid]))

    def test_htmx_request_gets_only_the_content_partial(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, HTTP_HX_REQUEST="true")
        self.assertTemplateUsed(response, "dashboard/partials/assessment_list_content.html")
        self.assertTemplateNotUsed(response, "dashboard/assessment_list.html")

    def test_sidebar_links_to_assessments_on_dashboard_pages(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("dashboard")), f'href="{self.url}"')

    def test_anonymous_users_are_sent_to_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_old_history_and_profile_urls_redirect_into_the_dashboard(self):
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(reverse("gtm:history")), self.url, fetch_redirect_response=False, status_code=301)
        self.assertRedirects(self.client.get(reverse("gtm:profile")), reverse("profile"), fetch_redirect_response=False, status_code=301)

    def test_deleting_returns_to_the_dashboard_list(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("gtm:delete_assessment", args=[self.done.uuid]))
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
