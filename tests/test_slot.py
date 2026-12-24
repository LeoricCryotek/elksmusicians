from datetime import timedelta

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from .test_schedule import ScheduleSetup


@tagged("post_install", "-at_install")
class TestMusicianSlot(ScheduleSetup, TransactionCase):

    def setUp(self):
        super().setUp()
        self._setup()

    def test_twelve_hour_times(self):
        labels = dict(self.perf1._fields["time_start_sel"].selection)
        self.assertEqual(self.perf1.time_start_sel, "1080")
        self.assertEqual(labels[self.perf1.time_start_sel], "6:00 PM")
        self.assertEqual(labels["360"], "6:00 AM")
        self.perf1.time_start_sel = "1170"
        self.assertEqual(self.perf1.time_start, 19.5)
        self.assertEqual(self.perf1.time_display, "7:30 PM – 9:00 PM")

    def test_am_pm_check_and_midnight(self):
        with self.assertRaises(ValidationError):
            self.perf1.write({"time_start": 18.0, "time_end": 9.0})     # 6 PM – 9 AM: wrong AM/PM
        self.perf1.write({"time_start": 21.0, "time_end": 1.0})         # 9 PM – 1 AM is fine
        self.assertEqual(self.perf1.stop_dt - self.perf1.start_dt, timedelta(hours=4))

    def test_rate_defaults(self):
        self.assertEqual(self.perf1.rate_type, "friday")
        lead = self.env["crm.lead"].create({"name": "B2", "is_musician_booking": True, "musician_name": "Solo Sam",
                                            "musician_email": "sam@band.test"})
        tuesday = self.friday + timedelta(days=4)
        perf = self.env["elks.musician.performance"].create({"lead_id": lead.id, "date": tuesday, "time_start": 18.0})
        self.assertEqual((perf.rate_type, perf.amount), ("weeknight", 150.0))

    def test_special_event_line(self):
        perf = self.env["elks.musician.performance"].create({
            "lead_id": self.lead.id, "date": self.friday + timedelta(days=14), "time_start": 20.0, "time_end": 23.5,
            "rate_type": "special", "amount": 350.0, "special_event": "New Year's Eve Party"})
        self.assertEqual(perf.amount, 350.0)
        self.lead.action_send_musician_schedule()
        self.assertIn("New Year&#39;s Eve Party", self._mails()[-1].body_html.replace("'", "&#39;"))
        perf._elks_respond("confirm")
        self.assertIn("New Year's Eve Party", perf.calendar_event_id.name)
        self.assertEqual(perf.purchase_id.amount_untaxed, 350.0)

    def test_offer_declined_date(self):
        self.lead.action_send_musician_schedule()
        self.perf1._elks_respond("decline", note="Out of town")
        band = self.env["res.partner"].create({"name": "The Backups", "is_company": True, "is_band": True,
                                               "email": "backups@band.test"})
        wiz = self.env["elks.musician.offer"].create({"performance_id": self.perf1.id, "partner_id": band.id})
        self.assertEqual(wiz.email, "backups@band.test")
        wiz.action_offer()
        new = self.perf1.offered_to_id
        self.assertTrue(new)
        self.assertNotEqual(new.lead_id, self.lead)
        self.assertEqual(new.lead_id.musician_band_id, band)
        self.assertEqual((new.date, new.time_start, new.amount), (self.perf1.date, 18.0, 200.0))
        self.assertEqual(new.state, "sent")
        self.assertEqual(new.offered_from_id, self.perf1)
        mail = self.env["mail.mail"].search([("model", "=", "crm.lead"), ("res_id", "=", new.lead_id.id),
                                             ("email_to", "!=", False)], order="id desc", limit=1)
        self.assertEqual((mail.email_to, mail.email_cc), ("backups@band.test", "sec@lodge.test"))
        # once offered, it can't be offered twice
        with self.assertRaises(UserError):
            self.env["elks.musician.offer"].create({"performance_id": self.perf1.id,
                                                    "partner_id": band.id}).action_offer()

    def test_offer_only_declined(self):
        band = self.env["res.partner"].create({"name": "Band B", "is_band": True, "email": "b@band.test"})
        with self.assertRaises(UserError):
            self.env["elks.musician.offer"].create({"performance_id": self.perf2.id,
                                                    "partner_id": band.id}).action_offer()

    def test_sales_buttons_hidden_on_musician_bookings(self):
        arch = self.env["crm.lead"].get_views([(False, "form")])["views"]["form"]["arch"]
        for name in ("action_set_won_rainbowman", "action_sale_quotations_new"):
            chunk = arch.split('name="%s"' % name, 1)[1].split(">", 1)[0]
            self.assertIn("is_musician_booking", chunk, name)
