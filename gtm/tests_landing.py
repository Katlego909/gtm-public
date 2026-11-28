from django.test import TestCase
from django.urls import reverse


class LandingPageTests(TestCase):
    def test_anonymous_landing_shows_platform_and_honest_access_copy(self):
        response = self.client.get(reverse("gtm:landing"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        # Platform features shown with real product screenshots, not just the questionnaire.
        for shot in ("score-card", "score-trend", "dash-tiles", "agent-chips", "task-card", "gap-tiles", "gap-card", "task-stats", "todo-card", "impact-value", "ws-members"):
            self.assertIn(f"images/landing/{shot}.webp", html)
        self.assertIn("Needs approval", html)
        for phrase in ("Charlie", "Milo", "Remy"):
            self.assertIn(phrase, html)
        # Human-in-the-loop is a headline feature, not a footnote.
        self.assertIn("You make the call", html)
        self.assertIn("Where the AI helps, and where it stops", html)
        self.assertIn("Is everything handled by the AI?", html)
        self.assertIn("Agents plan. You approve.", html)
        # Signup is invite-only, so the page must say so and link to a way in.
        self.assertIn("invite-only beta", html)
        self.assertIn("Request access", html)
        self.assertIn(reverse("account_signup"), html)
        self.assertIn(reverse("gtm:contact"), html)

    def test_landing_has_no_gradient_or_stale_claims(self):
        html = self.client.get(reverse("gtm:landing")).content.decode()
        self.assertNotIn("bg-gradient", html)
        self.assertNotIn("Unlimited assessments", html)
        self.assertNotIn("without signing up", html)

    def test_start_page_requires_login(self):
        response = self.client.get(reverse("gtm:start"))
        self.assertEqual(response.status_code, 302)
