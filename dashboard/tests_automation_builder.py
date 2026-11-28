"""
The New automation form in the Automations panel: who can use it, that it
builds the same rules an agent plan would (it validates through the engine's
own gtm.automations.validate), and that its responses stay inside the modal.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse

from dashboard.models import GapAnalysisMetric
from gtm.models import Automation
from gtm.models_workspace import Workspace, WorkspaceMembership

User = get_user_model()
MODAL = "#modal-content"


@override_settings(SECURE_SSL_REDIRECT=False)
class AutomationBuilderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username="ab-admin", password="pass1234", email="ab@test.com")
        cls.contributor = User.objects.create_user(username="ab-contrib", password="pass1234", email="abc@test.com")
        cls.outsider = User.objects.create_user(username="ab-out", password="pass1234", email="abo@test.com")
        cls.workspace = Workspace.objects.create(name="Builder Co")
        WorkspaceMembership.objects.create(workspace=cls.workspace, user=cls.admin, role="admin", is_active=True)
        WorkspaceMembership.objects.create(workspace=cls.workspace, user=cls.contributor, role="contributor", is_active=True)

    def url(self, name="automation_create"):
        return f"{reverse(name)}?workspace={self.workspace.id}"

    def post(self, **fields):
        data = {"name": "Closed gap alert", "trigger": "gap_closed", "frequency": "weekly", "action": "notify",
                "recipients": "admins", "message": "A gap closed."}
        data.update(fields)
        return self.client.post(self.url(), data)

    def setUp(self):
        self.client.force_login(self.admin)


class CreateTests(AutomationBuilderTests):
    def test_form_opens_inside_the_modal(self):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Retarget"], MODAL)
        self.assertContains(response, 'id="automation-form"')
        self.assertContains(response, "When a gap is closed")

    def test_notify_rule_is_created_with_the_engines_config(self):
        response = self.post()

        automation = Automation.objects.get(workspace=self.workspace)
        self.assertEqual(automation.trigger, "gap_closed")
        self.assertEqual(automation.action, "notify")
        self.assertEqual(automation.config, {"recipients": ["admins"], "message": "A gap closed."})
        self.assertEqual(automation.created_by, self.admin)
        self.assertEqual(automation.agent_type, "")
        self.assertIsNone(automation.created_by_run)
        self.assertIsNotNone(automation.next_run_at)
        # Lands back on the list, in the modal, showing the new rule.
        self.assertEqual(response["HX-Retarget"], MODAL)
        self.assertContains(response, "Closed gap alert")
        self.assertNotContains(response, 'id="automation-form"')

    def test_create_task_rule_with_assignee_and_due_date(self):
        self.post(
            trigger="schedule", action="create_task", note="Review pipeline", assignee="ab-contrib", due_in_days="3",
        )
        automation = Automation.objects.get(workspace=self.workspace)
        self.assertEqual(automation.config, {"note": "Review pipeline", "assignee": "ab-contrib", "due_in_days": 3})

    def test_metric_rule_needs_an_existing_gap(self):
        response = self.post(trigger="metric_off_target", metric="Win Rate")
        self.assertContains(response, "no &#x27;Win Rate&#x27; gap in this workspace yet")
        self.assertFalse(Automation.objects.exists())

        GapAnalysisMetric.objects.create(
            workspace=self.workspace, user=self.admin, category="Sales Efficiency", metric="Win Rate",
            current=10, target=20, priority="High", recommendation="x",
        )
        self.post(trigger="metric_off_target", metric="Win Rate")
        self.assertEqual(Automation.objects.get().config["metric"], "Win Rate")


class ValidationTests(AutomationBuilderTests):
    def test_errors_stay_in_the_modal_and_keep_the_form(self):
        response = self.post(message="")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Retarget"], MODAL)
        self.assertContains(response, 'id="automation-form"')
        self.assertContains(response, "Write the message to send.")
        self.assertFalse(Automation.objects.exists())

    def test_required_fields_get_plain_messages(self):
        self.assertContains(self.post(trigger="metric_off_target", metric=""), "Choose the gap metric to watch.")
        self.assertContains(self.post(action="create_task", note=""), "Say what the task should be.")
        self.assertContains(self.post(recipients=""), "Say who to notify.")
        self.assertContains(self.post(name=""), "This field is required.")
        self.assertFalse(Automation.objects.exists())

    def test_overdue_tasks_can_only_notify(self):
        response = self.post(trigger="tasks_overdue", action="create_task", note="Chase")
        self.assertContains(response, "can only notify")
        self.assertFalse(Automation.objects.exists())

    def test_unknown_people_are_rejected(self):
        self.assertContains(self.post(recipients="nobody-here"), "no teammate matches")
        self.assertContains(
            self.post(trigger="schedule", action="create_task", note="x", assignee="nobody-here"),
            "no teammate or agent matches",
        )
        self.assertFalse(Automation.objects.exists())

    def test_a_forged_trigger_is_rejected(self):
        self.assertContains(self.post(trigger="drop_database"), "Select a valid choice")
        self.assertFalse(Automation.objects.exists())


class AccessTests(AutomationBuilderTests):
    def test_contributors_cannot_create(self):
        self.client.force_login(self.contributor)
        for response in (self.client.get(self.url()), self.post()):
            self.assertContains(response, "don&#x27;t have permission to create automations")
            self.assertNotContains(response, 'id="automation-form"')
        self.assertFalse(Automation.objects.exists())

    def test_non_members_get_404(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.post().status_code, 404)
        self.assertFalse(Automation.objects.exists())

    def test_cannot_create_in_a_workspace_you_do_not_belong_to(self):
        other = Workspace.objects.create(name="Other Co")
        response = self.client.post(f"{reverse('automation_create')}?workspace={other.id}", {
            "name": "x", "trigger": "gap_closed", "frequency": "weekly", "action": "notify",
            "recipients": "admins", "message": "m",
        })
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Automation.objects.exists())

    def test_anonymous_users_are_redirected(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url()).status_code, 302)

    def test_the_panel_offers_the_button_only_to_people_who_can_create(self):
        self.assertContains(self.client.get(self.url("automations_panel")), "New automation")
        self.client.force_login(self.contributor)
        self.assertNotContains(self.client.get(self.url("automations_panel")), "New automation")
