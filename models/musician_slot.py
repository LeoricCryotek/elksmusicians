"""Per-date details on a musician's schedule: 12-hour time pickers (no 06:00 that means 6 PM), the rate for that
date (Friday, weeknight or a special event with its own price and name), and re-offering a declined date to
another act."""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

MAX_HOURS = 8

LINE_RATES = [("friday", "Friday night $200"), ("weeknight", "Weeknight $150"), ("special", "Special event")]
LINE_PRICES = {"friday": 200.0, "weeknight": 150.0}


def _time_choices():
    out = []
    for minutes in range(0, 24 * 60, 15):
        h, m = divmod(minutes, 60)
        out.append((str(minutes), "%d:%02d %s" % (h % 12 or 12, m, "AM" if h < 12 else "PM")))
    return out


def _to_sel(value):
    if value is False or value is None:
        return False
    minutes = int(round(value * 60 / 15.0)) * 15 % (24 * 60)
    return str(minutes)


class MusicianPerformanceSlot(models.Model):
    _inherit = "elks.musician.performance"

    time_start_sel = fields.Selection(_time_choices(), "Musician Starts At", compute="_compute_time_sel",
                                      inverse="_inverse_time_start_sel", readonly=False)
    time_end_sel = fields.Selection(_time_choices(), "Musician Ends At", compute="_compute_time_sel",
                                    inverse="_inverse_time_end_sel", readonly=False)
    rate_type = fields.Selection(LINE_RATES, "Musician Rate", help="Friday and weeknight pay the standard rate; "
                                 "a special event pays what you enter.")
    special_event = fields.Char("Musician Special Event", help="Shown to the musician and on the calendar, "
                                "e.g. New Year's Eve Party.")
    offered_from_id = fields.Many2one("elks.musician.performance", "Musician Offered In Place Of", copy=False,
                                      readonly=True, ondelete="set null")
    offered_to_id = fields.Many2one("elks.musician.performance", "Musician Re-offered To", copy=False,
                                    readonly=True, ondelete="set null")
    offered_to_act = fields.Char(related="offered_to_id.act_name", string="Musician Re-offered To Act")

    @api.depends("time_start", "time_end")
    def _compute_time_sel(self):
        for perf in self:
            perf.time_start_sel = _to_sel(perf.time_start) if perf.time_start else False
            perf.time_end_sel = _to_sel(perf.time_end) if perf.time_end else False

    def _inverse_time_start_sel(self):
        for perf in self:
            perf.time_start = int(perf.time_start_sel) / 60.0 if perf.time_start_sel else 0.0

    def _inverse_time_end_sel(self):
        for perf in self:
            perf.time_end = int(perf.time_end_sel) / 60.0 if perf.time_end_sel else 0.0

    @api.constrains("time_start", "time_end")
    def _check_length(self):
        for perf in self.filtered(lambda p: p.time_start and p.time_end):
            hours = (perf.time_end - perf.time_start) % 24
            if hours > MAX_HOURS:
                raise ValidationError(_(
                    "%(day)s: %(time)s is %(h)s hours long. Check AM / PM on the start and end times.",
                    day=perf.date and perf.date.strftime("%b %d, %Y") or "", time=perf.time_display,
                    h=("%.2f" % hours).rstrip("0").rstrip(".")))

    # -- one musician per date ----------------------------------------------
    def _elks_conflicts(self):
        """Other acts already holding this date (sent or confirmed). Special events can overlap anything; a
        declined or canceled date is free again, which is how a re-offer to another act gets through."""
        self.ensure_one()
        if not self.date or self.rate_type == "special":
            return self.browse()
        own = [self._origin.id] if self._origin else []
        return self.sudo().search([("id", "not in", own), ("date", "=", self.date),
                                   ("state", "in", ("sent", "confirmed")), ("rate_type", "!=", "special")])

    def _elks_conflict_text(self):
        self.ensure_one()
        other = self._elks_conflicts()
        if not other:
            return False
        who = ", ".join("%s (%s)" % (o.act_name or o.lead_id.name, dict(o._fields["state"].selection)[o.state].lower())
                        for o in other)
        return _("%(day)s is already held by %(who)s. A date goes to one musician at a time: wait for them to "
                 "decline, or make this a special event.", day=self.date.strftime("%A, %B %d, %Y").replace(" 0", " "),
                 who=who)

    @api.constrains("date", "state", "rate_type")
    def _check_double_booking(self):
        for perf in self.filtered(lambda p: p.state not in ("declined", "canceled")):
            msg = perf._elks_conflict_text()
            if msg:
                raise ValidationError(msg)

    @api.onchange("date", "rate_type")
    def _onchange_double_booking(self):
        msg = self._elks_conflict_text() if self.state not in ("declined", "canceled") else False
        if msg:
            return {"warning": {"title": _("Date already taken"), "message": msg}}

    # -- rate per date -------------------------------------------------------
    @api.model
    def _default_rate_type(self, lead, day):
        if lead.rate_type in LINE_PRICES:
            return lead.rate_type
        if lead.rate_type in ("special", "specialty"):
            return "special"
        if day:
            return "friday" if day.weekday() == 4 else ("weeknight" if day.weekday() < 4 else "special")
        return False

    @api.onchange("date")
    def _onchange_date_rate(self):
        if self.date and not self.rate_type and self.lead_id:
            self.rate_type = self._default_rate_type(self.lead_id, self.date)

    @api.onchange("rate_type")
    def _onchange_rate_type(self):
        if self.rate_type in LINE_PRICES:
            self.amount = LINE_PRICES[self.rate_type]
        elif self.rate_type == "special" and self.amount in LINE_PRICES.values():
            self.amount = self.lead_id.specialty_amount or 0.0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            lead = self.env["crm.lead"].browse(vals.get("lead_id"))
            if not vals.get("rate_type") and lead and vals.get("date"):
                vals["rate_type"] = self._default_rate_type(lead, fields.Date.to_date(vals["date"]))
            if "amount" not in vals and vals.get("rate_type") in LINE_PRICES:
                vals["amount"] = LINE_PRICES[vals["rate_type"]]
            elif "amount" not in vals and vals.get("rate_type") == "special":
                vals["amount"] = lead.specialty_amount or 0.0
        return super().create(vals_list)

    def _elks_title(self):
        title = super()._elks_title()
        return "%s – %s" % (title, self.special_event) if self.special_event else title

    # -- re-offer a declined date -------------------------------------------
    def action_elks_offer_other(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "elks.musician.offer", "view_mode": "form",
                "target": "new", "name": _("Offer this date to another musician"),
                "context": {"default_performance_id": self.id}}
