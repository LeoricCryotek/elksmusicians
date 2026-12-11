import re

from odoo import _, api, fields, models


def phone_key(number):
    """Normalise a phone number for duplicate matching.

    Strips everything but digits and keeps the last 10, so
    "(208) 555-0101", "208.555.0101" and "+1 208 555 0101" all match.
    Numbers with fewer than 7 digits are too short to match safely.
    """
    digits = re.sub(r"\D", "", number or "")
    if len(digits) < 7:
        return False
    return digits[-10:]


class ResPartner(models.Model):
    _inherit = "res.partner"

    is_band = fields.Boolean("Musician Band (Is a Band)", index=True)
    is_musician = fields.Boolean("Musician (Is a Musician)", index=True)
    phone_match_key = fields.Char(
        "Musician Phone Match Key", compute="_compute_phone_match_key", store=True, index=True,
        help="Digits-only phone (last 10) used to match duplicate contacts.")

    band_member_ids = fields.Many2many(
        "res.partner", "elks_band_member_rel", "band_id", "member_id",
        string="Musician Band Members", domain=[("is_company", "=", False)])
    member_band_ids = fields.Many2many(
        "res.partner", "elks_band_member_rel", "member_id", "band_id",
        string="Musician Bands", domain=[("is_band", "=", True)])

    musician_booking_count = fields.Integer("Musician Rate Sheet Count", compute="_compute_musician_bookings")
    musician_tax_document_ids = fields.Many2many(
        "ir.attachment", string="Musician 1099 / W-9 Documents",
        compute="_compute_musician_bookings")
    same_phone_partner_ids = fields.Many2many(
        "res.partner", string="Musician Same-Phone Contacts",
        compute="_compute_same_phone_partner_ids")

    @api.depends("phone")
    def _compute_phone_match_key(self):
        for partner in self:
            partner.phone_match_key = phone_key(partner.phone)

    def action_elks_remove_from_musicians(self):
        """Take contacts off the Musicians / Bands lists without deleting them: only the
        Musician / Band flags are cleared; the contact, its bookings, rate sheets and W-9s
        stay. Tick "Musician" or "Musician Band" on the contact to put it back (a new
        website booking from them also puts them back)."""
        for partner in self.filtered(lambda p: p.is_musician or p.is_band):
            was = ", ".join(n for n, f in (("Musicians", partner.is_musician), ("Bands", partner.is_band)) if f)
            partner.write({"is_musician": False, "is_band": False})
            partner.message_post(body=_("Removed from the %(lists)s list by %(user)s. The contact and its "
                                        "bookings are kept.", lists=was, user=self.env.user.name))
        return True

    def _musician_booking_domain(self):
        self.ensure_one()
        return [
            ("is_musician_booking", "=", True),
            "|", ("musician_band_id", "=", self.id), ("musician_contact_id", "=", self.id),
        ]

    def _compute_musician_bookings(self):
        Lead = self.env["crm.lead"]
        for partner in self:
            if not partner.id:
                partner.musician_booking_count = 0
                partner.musician_tax_document_ids = False
                continue
            leads = Lead.search(partner._musician_booking_domain())
            partner.musician_booking_count = len(leads)
            partner.musician_tax_document_ids = leads.tax_document_ids

    @api.depends("phone_match_key")
    def _compute_same_phone_partner_ids(self):
        for partner in self:
            if partner.phone_match_key and partner.id:
                partner.same_phone_partner_ids = self.search([
                    ("phone_match_key", "=", partner.phone_match_key),
                    ("id", "!=", partner.id),
                    ("is_company", "=", False),
                ])
            else:
                partner.same_phone_partner_ids = False

    @api.model
    def _elks_find_person_by_phone(self, phone):
        """Return the oldest individual contact whose phone matches, or empty."""
        key = phone_key(phone)
        if not key:
            return self.browse()
        return self.search(
            [("phone_match_key", "=", key), ("is_company", "=", False)],
            order="id", limit=1)

    @api.model
    def _elks_find_band_by_name(self, name):
        name = (name or "").strip()
        if not name:
            return self.browse()
        return self.search(
            [("is_band", "=", True), ("name", "=ilike", name)], order="id", limit=1)

    def action_view_musician_bookings(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "elksmusicians.action_musician_bookings")
        action["domain"] = self._musician_booking_domain()
        ctx = {"default_is_musician_booking": True, "default_type": "opportunity"}
        if self.is_band:
            ctx["default_musician_band_id"] = self.id
        else:
            ctx["default_musician_contact_id"] = self.id
        action["context"] = ctx
        return action
