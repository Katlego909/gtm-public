"""
Event triggers for automations: a gap is closed, an assessment is completed,
the overall score drops. Each looks only at what happened since the
automation last ran (or was created), so nothing fires for old events and no
event is seen by two runs.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from dashboard.models import GapAnalysisMetric, Notification
from gtm.automations import AutomationError, create_automation, describe, run_automation, validate
from gtm.models import AssessmentSession, Automation, ResultSnapshot
from gtm.models_workspace import Workspace, WorkspaceMembership

User = get_user_model()
NEW_TRIGGERS = ["gap_closed", "assessment_completed", "score_dropped"]


class EventTriggerBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username="evt-admin", password="pass1234", email="evt@test.com")
        cls.workspace = Workspace.objects.create(name="Events Co")
        WorkspaceMembership.objects.create(workspace=cls.workspace, user=cls.admin, role="admin", is_active=True)

    def make(self, trigger, action="notify", **overrides):
        config = {"recipients": ["admins"], "message": "FYI."} if action == "notify" else {"note": "Follow up"}
        automation = create_automation(
            workspace=self.workspace, name=f"{trigger} rule", trigger=trigger, frequency="daily",
            action=action, config=config, created_by=self.admin,
        )
        # Created 10 days ago and due now, so there is a window for events to land in.
        Automation.objects.filter(pk=automation.pk).update(
            created_at=timezone.now() - timedelta(days=10), next_run_at=timezone.now() - timedelta(minutes=1),
            **overrides,
        )
        automation.refresh_from_db()
        return automation

    def run_rule(self, automation):
        return run_automation(automation, now=timezone.now())

    def close_gap(self, days_ago, metric="Win Rate"):
        return GapAnalysisMetric.objects.create(
            workspace=self.workspace, user=self.admin, category="Sales Efficiency", metric=metric,
            current=30, target=20, priority="High", recommendation="x", status="closed",
            closed_reason="manual", closed_at=timezone.now() - timedelta(days=days_ago),
        )

    def snapshot(self, overall, days_ago, company="Events Co"):
        session = AssessmentSession.objects.create(
            owner_client_id=f"evt-{overall}-{days_ago}", user=self.admin, workspace=self.workspace,
            company_name=company, is_completed=True,
        )
        snap = ResultSnapshot.objects.create(session=session, overall=overall, category_breakdown={})
        ResultSnapshot.objects.filter(pk=snap.pk).update(created_at=timezone.now() - timedelta(days=days_ago))
        return snap


class GapClosedTests(EventTriggerBase):
    def test_a_gap_closed_since_the_last_run_fires(self):
        automation = self.make("gap_closed")
        self.close_gap(days_ago=2)

        run = self.run_rule(automation)

        self.assertEqual(run.outcome, "acted")
        self.assertIn("Win Rate", run.detail)
        self.assertTrue(Notification.objects.filter(recipient=self.admin, title=automation.name).exists())

    def test_a_gap_closed_before_the_automation_existed_is_ignored(self):
        automation = self.make("gap_closed")
        self.close_gap(days_ago=30)
        self.assertEqual(self.run_rule(automation).outcome, "skipped")

    def test_an_event_is_seen_by_one_run_only(self):
        automation = self.make("gap_closed")
        self.close_gap(days_ago=2)
        self.assertEqual(self.run_rule(automation).outcome, "acted")

        Automation.objects.filter(pk=automation.pk).update(next_run_at=timezone.now() - timedelta(minutes=1))
        automation.refresh_from_db()
        self.assertEqual(self.run_rule(automation).outcome, "skipped")

    def test_open_gaps_do_not_fire(self):
        automation = self.make("gap_closed")
        GapAnalysisMetric.objects.create(
            workspace=self.workspace, user=self.admin, category="Sales Efficiency", metric="Win Rate",
            current=10, target=20, priority="High", recommendation="x",
        )
        self.assertEqual(self.run_rule(automation).outcome, "skipped")


class AssessmentTriggerTests(EventTriggerBase):
    def test_a_new_assessment_fires_assessment_completed(self):
        automation = self.make("assessment_completed")
        self.snapshot(72, days_ago=1)
        run = self.run_rule(automation)
        self.assertEqual(run.outcome, "acted")
        self.assertIn("72", run.detail)

    def test_an_old_assessment_does_not_fire(self):
        automation = self.make("assessment_completed")
        self.snapshot(72, days_ago=30)
        self.assertEqual(self.run_rule(automation).outcome, "skipped")

    def test_score_drop_fires_with_both_scores(self):
        automation = self.make("score_dropped")
        self.snapshot(80, days_ago=40)
        self.snapshot(70, days_ago=1)
        run = self.run_rule(automation)
        self.assertEqual(run.outcome, "acted")
        self.assertIn("80", run.detail)
        self.assertIn("70", run.detail)

    def test_an_improvement_does_not_fire_score_dropped(self):
        automation = self.make("score_dropped")
        self.snapshot(60, days_ago=40)
        self.snapshot(75, days_ago=1)
        self.assertEqual(self.run_rule(automation).outcome, "skipped")

    def test_a_first_assessment_has_nothing_to_drop_from(self):
        automation = self.make("score_dropped")
        self.snapshot(50, days_ago=1)
        self.assertEqual(self.run_rule(automation).outcome, "skipped")

    def test_other_workspaces_assessments_are_ignored(self):
        automation = self.make("assessment_completed")
        other = Workspace.objects.create(name="Other Co")
        session = AssessmentSession.objects.create(
            owner_client_id="other", user=self.admin, workspace=other, company_name="Other", is_completed=True,
        )
        ResultSnapshot.objects.create(session=session, overall=40, category_breakdown={})
        self.assertEqual(self.run_rule(automation).outcome, "skipped")


class DefinitionTests(EventTriggerBase):
    def test_every_new_trigger_accepts_both_actions(self):
        for trigger in NEW_TRIGGERS:
            for action, config in (
                ("notify", {"recipients": ["admins"], "message": "FYI"}),
                ("create_task", {"note": "Follow up"}),
            ):
                self.assertEqual(validate(self.workspace, trigger, "weekly", action, config), [], (trigger, action))

    def test_every_trigger_can_be_described(self):
        for trigger, _ in Automation.TRIGGER_CHOICES:
            config = {"metric": "Win Rate"} if trigger == "metric_off_target" else {}
            automation = Automation(
                workspace=self.workspace, name="x", trigger=trigger, frequency="weekly", action="notify",
                config={**config, "recipients": ["admins"], "message": "m"},
            )
            self.assertTrue(describe(automation))

    def test_an_unknown_trigger_is_still_rejected(self):
        with self.assertRaises(AutomationError):
            create_automation(
                workspace=self.workspace, name="x", trigger="nonsense", frequency="daily",
                action="notify", config={"recipients": ["admins"], "message": "m"},
            )
