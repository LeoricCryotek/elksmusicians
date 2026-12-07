import base64
from datetime import date

from odoo.tests import Form, TransactionCase, new_test_user, tagged

# 1x1 transparent PNG used as a signature
SIG = base64.b64encode(base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="))


@tagged("post_install", "-at_install")
class TestMusicians(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login="ms_sales", groups="sales_team.group_sale_salesman")
        team = cls.env.ref("elksmusicians.crm_team_musicians")
        # same defaults the "Rate Sheets" menu action sets
        cls.Lead = cls.env["crm.lead"].with_user(cls.user).with_context(
            default_is_musician_booking=True, default_type="opportunity", default_team_id=team.id)

    def _book(self, **vals):
        base = {"name": "Booking", "is_musician_booking": True}
        base.update(vals)
        return self.Lead.create(base)

    def test_person_and_band_created_and_linked(self):
        lead = self._book(musician_name="Joe Strummer", musician_phone="(208) 555-0101",
                          musician_email="joe@example.com", band_name="The Clash")
        self.assertTrue(lead.musician_contact_id.is_musician)
        self.assertTrue(lead.musician_band_id.is_band)
        self.assertTrue(lead.musician_band_id.is_company)
        self.assertIn(lead.musician_contact_id, lead.musician_band_id.band_member_ids)
        self.assertEqual(lead.partner_id, lead.musician_band_id)
        # CRM action defaults must not leak onto the created contacts
        self.assertEqual(lead.musician_contact_id.type, "contact")

    def test_same_phone_different_format_two_bands_one_person(self):
        a = self._book(musician_name="Joe Strummer", musician_phone="208-555-0101", band_name="The Clash")
        b = self._book(musician_name="Joseph Strummer", musician_phone="+1 (208) 555.0101", band_name="The Mescaleros")
        self.assertEqual(a.musician_contact_id, b.musician_contact_id, "phone match must reuse contact")
        self.assertNotEqual(a.musician_band_id, b.musician_band_id)
        self.assertEqual(len(a.musician_contact_id.member_band_ids), 2)
        self.assertEqual(self.env["res.partner"].search_count([("phone_match_key", "=", "2085550101")]), 1)

    def test_band_reused_case_insensitive_and_second_member_added(self):
        a = self._book(musician_name="Mick Jones", musician_phone="2085550202", band_name="The Clash")
        b = self._book(musician_name="Paul Simonon", musician_phone="2085550303", band_name="  the clash ")
        self.assertEqual(a.musician_band_id, b.musician_band_id)
        self.assertEqual(len(a.musician_band_id.band_member_ids), 2)

    def test_placeholder_subject_renamed(self):
        lead = self._book(name="Musician Booking Request", musician_name="Joe", musician_phone="2085550909",
                          band_name="The Clash")
        self.assertEqual(lead.name, "The Clash – Musician Booking")
        kept = self._book(name="NYE Gala", musician_name="Joe", musician_phone="2085550909")
        self.assertEqual(kept.name, "NYE Gala")

    def test_website_style_submission(self):
        """Mimic the website form: standard contact fields + Musicians team, no flag."""
        team = self.env.ref("elksmusicians.crm_team_musicians")
        Lead = self.env["crm.lead"].sudo()
        lead = Lead.create({"name": "Musician Booking Request", "team_id": team.id,
                            "contact_name": "Web Wendy", "phone": "208-555-1111",
                            "email_from": "wendy@example.com", "band_name": "Web Band"})
        self.assertTrue(lead.is_musician_booking)
        self.assertEqual(lead.musician_name, "Web Wendy")
        self.assertEqual(lead.musician_contact_id.phone_match_key, "2085551111")
        self.assertIn(lead.musician_contact_id, lead.musician_band_id.band_member_ids)
        self.assertEqual(lead.name, "Web Band – Musician Booking")
        # separate musician fields win over the submitter
        lead2 = Lead.create({"name": "Musician Booking Request", "team_id": team.id,
                             "contact_name": "Manager Mike", "phone": "2085552222",
                             "musician_name": "Web Wendy", "musician_phone": "(208) 555-1111",
                             "band_name": "Other Band"})
        self.assertEqual(lead2.musician_contact_id, lead.musician_contact_id)

    def test_hidden_flag_forces_team(self):
        other = self.env["crm.team"].create({"name": "Website Team"})
        lead = self.env["crm.lead"].sudo().create({
            "name": "Musician Booking Request", "is_musician_booking": True, "team_id": other.id,
            "contact_name": "Flag Fran", "phone": "2085553333", "type": "lead"})
        self.assertEqual(lead.team_id, self.env.ref("elksmusicians.crm_team_musicians"))
        self.assertEqual(lead.name, "Flag Fran – Musician Booking")

    def test_action_dropdown_entry(self):
        models = self.env["ir.model"].get_compatible_form_models()
        entry = [m for m in models if m.get("website_form_key") == "elks_musician_registration"]
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry[0]["model"], "crm.lead")
        # the real Create an Opportunity entry must come first (editor matches by model)
        first = next(m for m in models if m["model"] == "crm.lead")
        self.assertNotEqual(first["website_form_key"], "elks_musician_registration")

    def test_website_whitelist(self):
        writable = self.env["ir.model"]._get("crm.lead").sudo()._get_form_writable_fields()
        for f in ("is_musician_booking", "band_name", "musician_name", "musician_phone", "musician_email", "terms_agreed", "w9_returned", "musician_notes", "tax_document_ids"):
            self.assertIn(f, writable)
        for f in ("rate_type", "specialty_amount", "officer_name", "musician_contact_id", "musician_signature"):
            self.assertNotIn(f, writable)

    def test_solo_act_no_band(self):
        lead = self._book(musician_name="Solo Sam", musician_phone="2085550404")
        self.assertFalse(lead.musician_band_id)
        self.assertEqual(lead.partner_id, lead.musician_contact_id)

    def test_write_intake_later_links(self):
        lead = self._book()
        self.assertFalse(lead.musician_contact_id)
        lead.write({"musician_name": "Late Larry", "musician_phone": "2085550505", "band_name": "Latecomers"})
        self.assertEqual(lead.musician_contact_id.name, "Late Larry")
        self.assertIn(lead.musician_contact_id, lead.musician_band_id.band_member_ids)

    def test_short_phone_does_not_match(self):
        a = self._book(musician_name="A", musician_phone="12")
        b = self._book(musician_name="B", musician_phone="12")
        self.assertNotEqual(a.musician_contact_id, b.musician_contact_id)

    def test_rates(self):
        lead = self._book(musician_name="R", musician_phone="2085550606", rate_type="friday",
                          performance_ids=[(0, 0, {"date": date(2026, 12, 11)}),
                                           (0, 0, {"date": date(2026, 12, 18)})])
        self.assertEqual(lead.rate_amount, 200)
        self.assertEqual(lead.rate_total, 400)
        lead.write({"rate_type": "specialty", "specialty_amount": 750})
        self.assertEqual(lead.rate_amount, 750)
        lead.rate_type = "weeknight"
        self.assertEqual(lead.rate_amount, 150)

    def test_form_onchange_suggests_rate(self):
        with Form(self.Lead) as f:
            f.name = "Form booking"
            with f.performance_ids.new() as p:
                p.date = date(2026, 12, 9)  # Wednesday
                p.time_start = 19.0
                p.time_end = 22.5
            self.assertEqual(f.rate_type, "weeknight")
            f.musician_name = "Form Fred"
            f.musician_phone = "2085550707"
        lead = f.record
        self.assertEqual(lead.performance_ids.time_display, "7:00 PM – 10:30 PM")
        self.assertTrue(lead.musician_contact_id)

    def test_print_attaches_pdf_to_lead_and_band(self):
        lead = self._book(musician_name="Joe Strummer", musician_phone="2085550101",
                          musician_email="joe@example.com", band_name="The Clash",
                          terms_agreed=True, w9_returned=True, rate_type="special",
                          specialty_amount=1500, officer_name="Danny Santiago",
                          musician_signature=SIG, officer_signature=SIG,
                          musician_signed_date=date(2026, 12, 6), officer_date=date(2026, 12, 6),
                          musician_notes="New Year's Eve gala",
                          performance_ids=[(0, 0, {"date": date(2026, 12, 31), "time_start": 20, "time_end": 24})])
        tax = self.env["ir.attachment"].with_user(self.user).with_context(default_type="binary").create({
            "name": "1099-NEC.pdf", "datas": base64.b64encode(b"%PDF-1.4 test"),
            "res_model": "crm.lead", "res_id": lead.id})
        lead.tax_document_ids = [(4, tax.id)]
        action = lead.action_print_rate_sheet()
        self.assertEqual(action["type"], "ir.actions.act_url")
        att = lead.rate_sheet_attachment_id
        # in test mode Odoo renders the report as HTML instead of PDF
        self.assertIn(b"The Clash", att.raw)
        self.assertIn(b"Danny Santiago", att.raw)
        self.assertIn(b"Thu 12/31/2026", att.raw)
        self.assertEqual((att.res_model, att.res_id), ("crm.lead", lead.id))
        band_atts = self.env["ir.attachment"].search(
            [("res_model", "=", "res.partner"), ("res_id", "=", lead.musician_band_id.id)])
        self.assertEqual(len(band_atts), 1)
        self.assertIn(tax, lead.musician_band_id.musician_tax_document_ids)
        self.assertIn(tax, lead.musician_contact_id.musician_tax_document_ids)
        self.assertEqual(lead.musician_band_id.musician_booking_count, 1)
