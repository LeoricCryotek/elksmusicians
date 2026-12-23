"""Offer a declined date to another musician or band: the slot (date, times, rate, pay, special event) goes onto
that act's booking (an open one, or a new one), and can be emailed to them right away like any schedule."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class MusicianOffer(models.TransientModel):
    _name = "elks.musician.offer"
    _description = "Offer a musician date to another act"

    performance_id = fields.Many2one("elks.musician.performance", required=True, readonly=True)
    when = fields.Char(compute="_compute_when", string="Date")
    partner_id = fields.Many2one("res.partner", "Musician or band", required=True,
                                 domain="['|', ('is_musician', '=', True), ('is_band', '=', True)]")
    email = fields.Char(compute="_compute_email", readonly=False, store=True,
                        help="Where the schedule is sent. Filled in from the contact.")
    send_now = fields.Boolean("Email them the date now", default=True)

    @api.depends("performance_id")
    def _compute_when(self):
        for wiz in self:
            perf = wiz.performance_id
            wiz.when = perf and "%s, %s" % perf._when_text() or False

    @api.depends("partner_id")
    def _compute_email(self):
        for wiz in self:
            p = wiz.partner_id
            wiz.email = p.email or p.band_member_ids.filtered("email")[:1].email or False

    def _find_or_make_booking(self):
        p = self.partner_id
        Lead = self.env["crm.lead"]
        lead = Lead.search([("is_musician_booking", "=", True), ("active", "=", True),
                            "|", ("musician_band_id", "=", p.id), ("musician_contact_id", "=", p.id)],
                           order="id desc", limit=1)
        if lead:
            if self.email and not lead.musician_email:
                lead.musician_email = self.email
            return lead
        person = p if not p.is_band or not p.is_company else p.band_member_ids[:1]
        vals = {"name": _("%s – Musician Booking", p.name), "is_musician_booking": True, "type": "opportunity",
                "user_id": self.performance_id.lead_id.user_id.id or False,
                "musician_name": person.name or p.name, "musician_phone": person.phone or p.phone,
                "musician_email": self.email, "musician_contact_id": person.id or False}
        if p.is_band:
            vals.update({"musician_band_id": p.id, "band_name": p.name})
        return Lead.create(vals)

    def action_offer(self):
        self.ensure_one()
        old = self.performance_id
        if old.state != "declined":
            raise UserError(_("Only a date the musician declined can be offered to someone else."))
        if old.offered_to_id:
            raise UserError(_("This date was already offered to %s.", old.offered_to_act))
        lead = self._find_or_make_booking()
        if lead == old.lead_id:
            raise UserError(_("Pick a different musician or band."))
        new = self.env["elks.musician.performance"].create({
            "lead_id": lead.id, "date": old.date, "time_start": old.time_start, "time_end": old.time_end,
            "rate_type": old.rate_type, "amount": old.amount, "special_event": old.special_event,
            "offered_from_id": old.id})
        old.offered_to_id = new
        day = old._when_text()[0]
        old.lead_id.message_post(body=_("%(day)s offered to %(act)s instead.", day=day, act=self.partner_id.name))
        lead.message_post(body=_("%(day)s offered here after %(act)s couldn't make it.", day=day,
                                 act=old.act_name))
        for act in old.lead_id.activity_ids.filtered(lambda a: day in (a.summary or "")):
            act.action_feedback(feedback=_("Offered to %s", self.partner_id.name))
        if self.send_now:
            if not lead._elks_musician_email():
                raise UserError(_("%s has no email. Add one here, or untick 'Email them the date now'.",
                                  self.partner_id.name))
            lead.action_send_musician_schedule()
        return {"type": "ir.actions.act_window", "res_model": "crm.lead", "res_id": lead.id, "view_mode": "form",
                "target": "current"}
