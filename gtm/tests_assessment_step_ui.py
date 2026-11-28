from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse

from gtm.models import AssessmentSession, Category, Question, Response


@override_settings(SECURE_SSL_REDIRECT=False)
class AssessmentStepPageTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="stepper", email="st@example.com", password="pass1234")
        self.client.force_login(self.user)
        self.categories = [Category.objects.create(name=n, weight=1.0) for n in ("Demand", "Conversion", "Delivery")]
        self.questions = []
        for c, cat in enumerate(self.categories):
            for i in range(2):
                self.questions.append(Question.objects.create(
                    id_code=f"T{c}{i}", category=cat, text=f"{cat.name} question {i + 1}?", weight=1.0,
                ))
        self.session = AssessmentSession.objects.create(owner_client_id="c", user=self.user, company_name="Step Co")

    def _step(self, n):
        return self.client.get(reverse("gtm:assessment_step", args=[self.session.uuid, n]))

    def test_first_step_lists_pillars_and_questions(self):
        response = self._step(1)
        self.assertEqual(response.status_code, 200)
        for name in ("Demand", "Conversion", "Delivery"):
            self.assertContains(response, name)
        self.assertContains(response, 'aria-current="step"')
        self.assertContains(response, "Demand question 1?")
        self.assertContains(response, 'id="rating-group-T00"')
        self.assertContains(response, 'id="answered-count"')

    def test_scale_names_every_level_without_a_legend_popup(self):
        response = self._step(1)
        for label in ("Ad hoc", "In progress", "Consistent", "Best-in-class"):
            self.assertContains(response, label)
        self.assertNotContains(response, "legend-modal")
        self.assertContains(response, 'name="T00"', count=5)

    def test_finished_pillar_links_back_once_answered(self):
        for q in self.questions[:2]:
            Response.objects.create(session=self.session, question=q, score=3)
        response = self._step(2)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("gtm:assessment_step", args=[self.session.uuid, 1]))
        self.assertContains(response, "Conversion question 1?")

    def test_ai_scored_pillar_keeps_its_upload_hooks(self):
        for q in self.questions[:4]:
            Response.objects.create(session=self.session, question=q, score=3)
        response = self._step(3)
        self.assertContains(response, 'id="delivery-panel"')
        self.assertContains(response, 'id="ai-panel-T20"')

    def test_each_pillar_gets_its_own_tone(self):
        self.assertContains(self._step(1), 'data-tone="blush"')
        for q in self.questions[:2]:
            Response.objects.create(session=self.session, question=q, score=3)
        self.assertContains(self._step(2), 'data-tone="sage"')

    def test_finishing_over_htmx_navigates_to_the_dashboard_report(self):
        """The report lives in another layout, so an HTMX submit must trigger a full page load."""
        for q in self.questions[:4]:
            Response.objects.create(session=self.session, question=q, score=3)
        url = reverse("gtm:assessment_step", args=[self.session.uuid, 3])
        report = reverse("assessment_report", args=[self.session.uuid])

        response = self.client.post(url, {"T20": "4", "T21": "2"}, HTTP_HX_REQUEST="true")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["HX-Redirect"], report)
