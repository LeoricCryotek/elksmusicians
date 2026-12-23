"""With the lodge Events module installed: a confirmation from the public page (a visitor in another time zone)
makes the Events booking, and the booking, its Events listing and the lodge calendar all keep lodge time."""
from unittest import SkipTest

from odoo.tests import TransactionCase, tagged

from .test_schedule import ScheduleSetup


@tagged("post_install", "-at_install")
class TestMusicianScheduleEvents(ScheduleSetup, TransactionCase):

    def setUp(self):
        super().setUp()
        if "x_is_elks_event" not in self.env["project.task"]._fields:
            raise SkipTest("lodge Events module not installed")
        self._setup()
        settings = self.env["elks.lodge.settings"].search([], limit=1) or self.env["elks.lodge.settings"].create({})
        self.project = settings.x_event_project_id or self.env["project.project"].create({"name": "Events"})
        self.cal_user = self.officer
        settings.write({"x_event_project_id": self.project.id, "x_event_calendar_user_id": self.cal_user.id})
        self.booked = self.env["project.task.type"].create({"name": "Booked", "project_ids": [(4, self.project.id)]})
        self.cancelled = self.env["project.task.type"].create({"name": "Cancelled",
                                                               "project_ids": [(4, self.project.id)]})
        self.music = self.env["elks.committee"].search([("name", "=ilike", "music")], limit=1) or \
            self.env["elks.committee"].create({"name": "Music"})
        self.visitor = self.env.ref("base.public_user")
        self.visitor.sudo().tz = "Europe/Brussels"

    def test_public_confirm_books_event_in_lodge_time(self):
        self.lead.action_send_musician_schedule()
        self.perf1.with_user(self.visitor)._elks_respond("confirm")
        perf = self.perf1
        task = perf.task_id
        self.assertTrue(task, "Events booking made")
        self.assertEqual(task.project_id, self.project)
        self.assertEqual(task.stage_id, self.booked)
        self.assertEqual(task.x_event_committee_id, self.music)
        self.assertTrue(task.x_is_elks_event)
        self.assertEqual(task.x_calendar_event_id, perf.calendar_event_id)
        self.assertEqual(perf.calendar_event_id.x_event_task_id, task)
        self.assertEqual(perf.calendar_event_id.user_id, self.cal_user)
        self.assertEqual(perf.calendar_event_id.start, perf.start_dt)
        self.assertEqual(task.date_deadline, perf.start_dt)
        listing = task.x_marketing_event_id
        if listing:
            self.assertEqual(listing.date_begin, perf.start_dt)
            self.assertEqual(listing.date_tz, "America/Los_Angeles")

        perf.write({"time_start": 19.5})          # officer moves it: links follow
        self.assertEqual(perf.calendar_event_id.start, perf.start_dt)
        self.assertEqual(task.date_deadline, perf.start_dt)

        perf.action_elks_cancel()
        self.assertEqual(task.stage_id, self.cancelled)
        self.assertFalse(perf.calendar_event_id.active)
