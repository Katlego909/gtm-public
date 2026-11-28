"""
Stale-measurement reminders (gtm.automations.send_measurement_reminders):
an open gap whose newest measurement -- or, if never measured, creation -- is
30+ days old is named in one weekly digest to the people who can approve
agent runs. The "already reminded" marker lives on the gap, so deleting a
notification can never make the hourly job repeat itself.
"""

from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from dashboard.models import GapAnalysisMetric, GapMetricMeasurement, Notification
from gtm.automations import (
    MEASUREMENT_REMINDER_EVERY,
    MEASUREMENT_REMINDER_TITLE,
    MEASUREMENT_STALE_AFTER,
    send_measurement_reminders,
)
from gtm.models_workspace import Workspace, WorkspaceMembership

User = get_user_model()
STALE = MEASUREMENT_STALE_AFTER + timedelta(days=1)

METRICS = [
    ("Win Rate", "Sales Efficiency"),
    ("Average Deal Size", "Sales Velocity"),
    ("Net Revenue Retention", "Customer Success"),
    ("Monthly Qualified Leads", "Lead Generation"),
    ("Product Qualified Leads", "Product Marketing"),
    ("CAC Payback Period", "Marketing ROI"),
]


class ReminderBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username="rem-admin", password="pass1234", email="a@test.com")
        cls.contributor = User.objects.create_user(username="rem-contrib", password="pass1234", email="c@test.com")
        cls.workspace = Workspace.objects.create(name="Reminder Co")
        WorkspaceMembership.objects.create(workspace=cls.workspace, user=cls.admin, role="admin", is_active=True)
        WorkspaceMembership.objects.create(workspace=cls.workspace, user=cls.contributor, role="contributor", is_active=True)

    def make_gap(self, metric="Win Rate", age_days=40, **kwargs):
        category = dict(METRICS)[metric]
        defaults = dict(
            workspace=self.workspace, user=self.admin, category=category, metric=metric,
            current=10, target=20, priority="High", recommendation="Improve it.",
        )
        defaults.update(kwargs)
        gap = GapAnalysisMetric.objects.create(**defaults)
        GapAnalysisMetric.objects.filter(pk=gap.pk).update(created_at=timezone.now() - timedelta(days=age_days))
        gap.refresh_from_db()
        return gap

    def measure(self, gap, age_days):
        measurement = GapMetricMeasurement.objects.create(gap_metric=gap, value=11, source="manual")
        GapMetricMeasurement.objects.filter(pk=measurement.pk).update(
            measured_at=timezone.now() - timedelta(days=age_days)
        )

    def reminders(self, user=None):
        return Notification.objects.filter(title=MEASUREMENT_REMINDER_TITLE, **({"recipient": user} if user else {}))


class StalenessTests(ReminderBase):
    def test_never_measured_gap_past_the_threshold_is_reminded_to_approvers_only(self):
        gap = self.make_gap(age_days=40)

        self.assertEqual(send_measurement_reminders(), 1)

        notice = self.reminders(self.admin).get()
        self.assertIn("Win Rate", notice.message)
        self.assertIn(str(self.workspace.id), notice.link)
        self.assertFalse(self.reminders(self.contributor).exists())
        gap.refresh_from_db()
        self.assertIsNotNone(gap.last_reminded_at)

    def test_new_gap_is_not_nagged(self):
        self.make_gap(age_days=5)
        self.assertEqual(send_measurement_reminders(), 0)
        self.assertFalse(self.reminders().exists())

    def test_recent_measurement_keeps_an_old_gap_fresh(self):
        gap = self.make_gap(age_days=90)
        self.measure(gap, age_days=3)
        self.assertEqual(send_measurement_reminders(), 0)

    def test_old_measurement_makes_a_gap_stale(self):
        gap = self.make_gap(age_days=90)
        self.measure(gap, age_days=45)
        self.measure(gap, age_days=60)
        self.assertEqual(send_measurement_reminders(), 1)

    def test_closed_gaps_are_ignored(self):
        self.make_gap(age_days=90, status="closed", closed_reason="manual")
        self.assertEqual(send_measurement_reminders(), 0)


class CadenceTests(ReminderBase):
    def test_a_gap_is_reminded_once_per_week_even_if_the_notice_is_deleted(self):
        self.make_gap()
        self.assertEqual(send_measurement_reminders(), 1)
        self.reminders().delete()  # a cleared notification must not trigger a repeat

        self.assertEqual(send_measurement_reminders(), 0)
        self.assertFalse(self.reminders().exists())

    def test_reminded_again_after_the_interval(self):
        self.make_gap()
        start = timezone.now()
        self.assertEqual(send_measurement_reminders(now=start), 1)
        self.assertEqual(send_measurement_reminders(now=start + MEASUREMENT_REMINDER_EVERY - timedelta(hours=1)), 0)
        self.assertEqual(send_measurement_reminders(now=start + MEASUREMENT_REMINDER_EVERY + timedelta(hours=1)), 1)

    def test_measuring_stops_the_reminders(self):
        gap = self.make_gap()
        self.assertEqual(send_measurement_reminders(), 1)
        self.measure(gap, age_days=0)
        later = timezone.now() + MEASUREMENT_REMINDER_EVERY + timedelta(days=1)
        self.assertEqual(send_measurement_reminders(now=later), 0)


class DigestTests(ReminderBase):
    def test_one_digest_per_workspace_lists_every_stale_gap(self):
        self.make_gap("Win Rate")
        self.make_gap("Average Deal Size")

        self.assertEqual(send_measurement_reminders(), 1)

        notice = self.reminders(self.admin).get()
        self.assertIn("Win Rate", notice.message)
        self.assertIn("Average Deal Size", notice.message)

    def test_long_lists_are_summarised(self):
        for metric, _ in METRICS:
            self.make_gap(metric)
        send_measurement_reminders()
        self.assertIn("and 1 more", self.reminders(self.admin).get().message)

    def test_personal_scope_gap_reminds_its_owner(self):
        gap = self.make_gap(workspace=None)
        self.assertEqual(send_measurement_reminders(), 1)
        notice = self.reminders(self.admin).get()
        self.assertEqual(notice.link, "/dashboard/gap-report/")
        self.assertIsNone(notice.workspace)
        gap.refresh_from_db()
        self.assertIsNotNone(gap.last_reminded_at)

    def test_workspace_without_approvers_is_not_marked(self):
        lonely = Workspace.objects.create(name="No Admin Co")
        WorkspaceMembership.objects.create(workspace=lonely, user=self.contributor, role="contributor", is_active=True)
        gap = self.make_gap(workspace=lonely)

        self.assertEqual(send_measurement_reminders(), 0)
        gap.refresh_from_db()
        self.assertIsNone(gap.last_reminded_at)

    def test_separate_workspaces_get_separate_digests(self):
        other = Workspace.objects.create(name="Other Co")
        WorkspaceMembership.objects.create(workspace=other, user=self.admin, role="admin", is_active=True)
        self.make_gap()
        self.make_gap(workspace=other)
        self.assertEqual(send_measurement_reminders(), 2)


class CommandTests(ReminderBase):
    def test_run_automations_sends_reminders_and_reports_them(self):
        self.make_gap()
        out = StringIO()
        call_command("run_automations", stdout=out)
        self.assertIn("Measurement reminders sent: 1", out.getvalue())
        self.assertTrue(self.reminders(self.admin).exists())
