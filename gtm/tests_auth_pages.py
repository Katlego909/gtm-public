"""
The sign-in and password-reset pages (gtm/templates/account/). Their info
cards carry an icon badge; at some point the icons were stripped and the
empty 48px boxes left behind, so every card showed a blank grey square. These
tests keep an icon in each badge and keep the reset flow rendering.
"""

import re
from pathlib import Path

from django.template.loader import render_to_string
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse

ACCOUNT_TEMPLATES = Path(__file__).resolve().parent / "templates" / "account"
# The leftover placeholder: the grey 48px box with nothing in it. Not any empty
# h-12 w-12 div, because the loading spinner in the base layout is empty by design.
EMPTY_BADGE = re.compile(r'<div[^>]*\bh-12 w-12 bg-gray-200\b[^>]*>\s*</div>')


class IconBadgeTests(TestCase):
    def test_no_account_template_has_an_empty_icon_box(self):
        for path in sorted(ACCOUNT_TEMPLATES.glob("*.html")):
            self.assertIsNone(
                EMPTY_BADGE.search(path.read_text(encoding="utf-8")),
                f"{path.name} has an empty icon box",
            )


@override_settings(SECURE_SSL_REDIRECT=False)
class ResetFlowRenderTests(TestCase):
    def assertIcons(self, html, *icons):
        for icon in icons:
            self.assertIn(f"fas {icon}", html)
        self.assertNotRegex(html, EMPTY_BADGE)

    def test_request_page_shows_the_inbox_icon(self):
        response = self.client.get(reverse("account_reset_password"))
        self.assertEqual(response.status_code, 200)
        self.assertIcons(response.content.decode(), "fa-envelope")

    def test_email_sent_page_shows_both_card_icons(self):
        response = self.client.get(reverse("account_reset_password_done"))
        self.assertEqual(response.status_code, 200)
        self.assertIcons(response.content.decode(), "fa-paper-plane", "fa-circle-question")

    def test_password_changed_page_shows_both_card_icons(self):
        response = self.client.get(reverse("account_reset_password_from_key_done"))
        self.assertEqual(response.status_code, 200)
        self.assertIcons(response.content.decode(), "fa-circle-check", "fa-lock")

    def test_change_password_page_shows_the_security_icon_but_not_on_a_bad_link(self):
        ok = render_to_string("account/password_reset_from_key.html", {"token_fail": False, "action_url": "/x/"})
        self.assertIcons(ok, "fa-shield-halved")
        bad = render_to_string("account/password_reset_from_key.html", {"token_fail": True})
        self.assertNotIn("fa-shield-halved", bad)  # the tips card is for the working link only
        self.assertNotRegex(bad, EMPTY_BADGE)

    def test_email_confirmation_page_shows_its_icon(self):
        html = render_to_string("account/email_confirm.html", {})
        self.assertIcons(html, "fa-circle-info")


@override_settings(SECURE_SSL_REDIRECT=False)
class ResetEmailTests(TestCase):
    """The reset email is ForgeGTM's own message, not allauth's default
    ("Hello from <hostname>!", a "[hostname]" subject, no HTML)."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth import get_user_model

        cls.user = get_user_model().objects.create_user(
            username="reset-me", email="reset-me@example.com", password="old-pass-1234",
        )

    def request_reset(self):
        from django.core import mail

        response = self.client.post(reverse("account_reset_password"), {"email": "reset-me@example.com"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        return mail.outbox[0]

    def test_subject_is_branded_and_unprefixed(self):
        self.assertEqual(self.request_reset().subject, "Reset your ForgeGTM password")

    def test_text_body_carries_the_link_and_no_hostname_greeting(self):
        message = self.request_reset()
        self.assertIn("/accounts/password/reset/key/", message.body)
        self.assertIn("ForgeGTM", message.body)
        self.assertNotIn("Hello from", message.body)
        self.assertNotIn("Thank you for using", message.body)

    def test_html_alternative_is_branded_with_a_button_and_the_same_link(self):
        message = self.request_reset()
        html = next(content for content, mimetype in message.alternatives if mimetype == "text/html")
        self.assertIn("Choose a new password", html)
        self.assertIn("&copy; 2026 ForgeGTM", html)
        link = re.search(r"https?://\S+/accounts/password/reset/key/\S+?/", message.body).group(0)
        self.assertIn(link, html)

    def test_unknown_address_gets_a_branded_notice_and_the_page_looks_the_same(self):
        """allauth emails unknown addresses too, so the page never reveals
        whether an account exists. That email is ForgeGTM's own as well, and
        carries no reset link."""
        from django.core import mail

        known = self.client.post(reverse("account_reset_password"), {"email": "reset-me@example.com"})
        mail.outbox.clear()
        unknown = self.client.post(reverse("account_reset_password"), {"email": "nobody@example.com"})

        self.assertEqual(unknown.status_code, known.status_code)
        self.assertEqual(unknown["Location"], known["Location"])
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.subject, "No ForgeGTM account for this address")
        self.assertEqual(message.to, ["nobody@example.com"])
        self.assertIn("no ForgeGTM account uses that address", message.body)
        self.assertNotIn("/password/reset/key/", message.body)
        self.assertNotIn("Hello from", message.body)
        html = next(content for content, mimetype in message.alternatives if mimetype == "text/html")
        self.assertIn("&copy; 2026 ForgeGTM", html)
