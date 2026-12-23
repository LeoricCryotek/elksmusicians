from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.elksmusicians.models.musician_schedule import MusicianPerformanceSchedule


def _next_friday():
    d = date.today() + timedelta(days=14)
    return d + timedelta(days=(4 - d.weekday()) % 7)


class ScheduleSetup:
    def _setup(self):
        self.env["ir.config_parameter"].sudo().set_param("elksmusicians.lodge_tz", "America/Los_Angeles")
        self.env["ir.config_parameter"].sudo().set_param("elksmusicians.secretary_email", "sec@lodge.test")
        self.officer = new_test_user(self.env, login="ms_officer", email="officer@lodge.test",
                                     groups="sales_team.group_sale_salesman,purchase.group_purchase_user")
        self.product = self.env["product.product"].create({"name": "Miscellaneous House Purchase", "type": "service"})
        self.friday = _next_friday()
        self.lead = self.env["crm.lead"].create({
            "name": "Booking", "is_musician_booking": True, "type": "opportunity", "user_id": self.officer.id,
            "musician_name": "Dan Faller", "musician_phone": "208-555-0177", "musician_email": "dan@band.test",
            "rate_type": "friday",
            "performance_ids": [(0, 0, {"date": self.friday, "time_start": 18.0, "time_end": 21.0}),
                                (0, 0, {"date": self.friday + timedelta(days=7), "time_start": 18.5})]})
        self.perf1, self.perf2 = self.lead.performance_ids.sorted("date")

    def _mails(self):
        return self.env["mail.mail"].search([("model", "=", "crm.lead"), ("res_id", "=", self.lead.id)], order="id")


@tagged("post_install", "-at_install")
class TestMusicianSchedule(ScheduleSetup, TransactionCase):

    def setUp(self):
        super().setUp()
        self._setup()

    def test_pay_and_lodge_time(self):
        self.assertEqual(self.perf1.amount, 200.0)
        # 6:00 PM Pacific is 01:00 or 02:00 UTC the next day, never 18:00 UTC
        self.assertEqual(self.perf1.start_dt.date(), self.friday + timedelta(days=1))
        self.assertIn(self.perf1.start_dt.hour, (1, 2))
        self.assertEqual(self.perf1.stop_dt - self.perf1.start_dt, timedelta(hours=3))

    def test_send_confirm_publish(self):
        self.lead.action_send_musician_schedule()
        self.assertEqual(set(self.lead.performance_ids.mapped("state")), {"sent"})
        mail = self._mails()[-1:]
        self.assertEqual(mail.email_to, "dan@band.test")
        self.assertEqual(mail.email_cc, "sec@lodge.test")
        self.assertIn("/musician/schedule/%s" % self.lead.musician_access_token, mail.body_html)
        self.assertIn("6:00 PM", mail.body_html)
        self.assertIn("200.00", mail.body_html)

        self.perf1._elks_respond("confirm")
        self.assertEqual(self.perf1.state, "confirmed")
        ev = self.perf1.calendar_event_id
        self.assertTrue(ev and ev.active)
        self.assertEqual((ev.start, ev.stop), (self.perf1.start_dt, self.perf1.stop_dt))
        self.assertIn(self.env.company.partner_id, ev.partner_ids)
        po = self.perf1.purchase_id
        self.assertEqual(po.state, "draft")
        self.assertEqual(po.amount_untaxed, 200.0)
        self.assertEqual(po.partner_id, self.lead.musician_contact_id)
        receipt = self._mails()[-1:]
        self.assertEqual(receipt.email_cc, "sec@lodge.test")
        self.assertTrue(receipt.attachment_ids.filtered(lambda a: a.mimetype == "text/calendar"))
        self.assertEqual(self.perf2.state, "sent")

    def test_change_after_confirm_resets(self):
        self.lead.action_send_musician_schedule()
        self.perf1._elks_respond("confirm")
        self.perf1.write({"time_start": 19.0, "amount": 250.0})
        self.assertEqual(self.perf1.state, "draft")
        self.assertTrue(self.perf1.changed)
        self.assertEqual(self.perf1.calendar_event_id.start, self.perf1.start_dt)
        self.assertEqual(self.perf1.purchase_id.amount_untaxed, 250.0)
        self.lead.action_send_musician_schedule()
        self.assertIn("Changed since we last sent it", self._mails()[-1].body_html)
        self.assertFalse(self.perf1.changed)

    def test_decline_and_cancel(self):
        self.lead.action_send_musician_schedule()
        self.perf1._elks_respond("confirm")
        self.perf1._elks_respond("decline", note="Sick")
        self.assertEqual(self.perf1.state, "declined")
        self.assertFalse(self.perf1.calendar_event_id.active)
        self.assertEqual(self.perf1.purchase_id.state, "cancel")
        self.assertTrue(self.lead.activity_ids.filtered(lambda a: a.user_id == self.officer))
        # changed their mind: confirm again makes a fresh PO and brings the entry back
        self.perf1._elks_respond("confirm")
        self.assertTrue(self.perf1.calendar_event_id.active)
        self.assertEqual(self.perf1.purchase_id.state, "draft")
        self.perf1.action_elks_cancel()
        self.assertEqual(self.perf1.state, "canceled")
        self.assertIn("Canceled", self._mails()[-1].subject)

    def test_reminders(self):
        self.lead.action_send_musician_schedule()
        self.perf1._elks_respond("confirm")
        day_before = self.friday - timedelta(days=1)
        with patch.object(MusicianPerformanceSchedule, "_lodge_today", lambda self: day_before):
            self.env["crm.lead"]._cron_musician_reminders()
            self.assertTrue(self.perf1.reminder_day_sent)
            n = len(self._mails())
            self.env["crm.lead"]._cron_musician_reminders()
            self.assertEqual(len(self._mails()), n, "one reminder only")

    def test_no_email_refuses(self):
        self.lead.musician_contact_id.email = False
        self.lead.write({"musician_email": False})
        with self.assertRaises(Exception):
            self.lead.action_send_musician_schedule()


@tagged("post_install", "-at_install")
class TestMusicianPage(ScheduleSetup, HttpCase):

    def setUp(self):
        super().setUp()
        self._setup()
        self.lead.action_send_musician_schedule()
        self.token = self.lead.musician_access_token

    def test_public_page_and_confirm(self):
        self.assertEqual(self.url_open("/musician/schedule/%s" % ("x" * 32)).status_code, 404)
        page = self.url_open("/musician/schedule/%s" % self.token)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Confirm this date", page.text)
        self.assertIn("6:00 PM", page.text)
        self.assertEqual(self.perf1.state, "sent", "opening the page changes nothing")
        csrf = page.text.split('name="csrf_token" value="')[1].split('"')[0]
        res = self.url_open("/musician/schedule/%s/answer" % self.token,
                            data={"csrf_token": csrf, "line_id": str(self.perf1.id), "answer": "confirm"})
        self.assertEqual(res.status_code, 200)
        self.assertIn("you're confirmed", res.text)
        self.perf1.invalidate_recordset()
        self.assertEqual(self.perf1.state, "confirmed")
        self.assertTrue(self.perf1.calendar_event_id)
