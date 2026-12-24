"""Musician schedule on each performance date: pay, the musician's answer, and what a confirmation publishes
(lodge calendar entry, Events booking under the Music committee, draft purchase order for the pay).

Every date and time here is the lodge's wall clock (the lodge time zone setting), never the viewer's, so the
musician, the secretary and the calendar always see the same 7:00 PM."""
import logging
from datetime import datetime, time as dtime, timedelta

import pytz

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

STATES = [("draft", "Not sent"), ("sent", "Waiting for musician"), ("confirmed", "Confirmed"),
          ("declined", "Can't make it"), ("canceled", "Canceled")]
SCHEDULE_KEYS = ("date", "time_start", "time_end", "amount", "special_event")
STANDARD_RATES = {"friday": 200.0, "weeknight": 150.0}
DEFAULT_TZ = "America/Los_Angeles"


def _clock(value, default_hour):
    if not value:
        return dtime(default_hour, 0)
    hours = int(value)
    return dtime(min(hours, 23), min(int(round((value - hours) * 60)), 59))


class MusicianPerformanceSchedule(models.Model):
    _inherit = "elks.musician.performance"

    currency_id = fields.Many2one(related="lead_id.company_currency", string="Musician Currency")
    amount = fields.Monetary("Musician Pay", currency_field="currency_id",
                             help="What the lodge pays for this performance. Filled in from the rate; change it if needed.")
    state = fields.Selection(STATES, "Musician Status", default="draft", required=True, copy=False)
    changed = fields.Boolean("Musician Changed Since Sent", copy=False,
                             help="Date, time or pay changed after the musician saw it: send the schedule again.")
    sent_date = fields.Datetime("Musician Sent On", copy=False, readonly=True)
    response_date = fields.Datetime("Musician Answered On", copy=False, readonly=True)
    response_note = fields.Text("Musician Note", copy=False)
    start_dt = fields.Datetime("Musician Starts", compute="_compute_window", store=True)
    stop_dt = fields.Datetime("Musician Ends", compute="_compute_window", store=True)
    act_name = fields.Char("Musician Act", compute="_compute_act_name")
    calendar_event_id = fields.Many2one("calendar.event", "Musician Calendar Entry", copy=False, readonly=True)
    task_id = fields.Many2one("project.task", "Musician Event Booking", copy=False, readonly=True)
    purchase_id = fields.Many2one("purchase.order", "Musician Purchase Order", copy=False, readonly=True)
    reminder_week_sent = fields.Boolean("Musician Week Reminder Sent", copy=False)
    reminder_day_sent = fields.Boolean("Musician Day Reminder Sent", copy=False)
    nudge_sent = fields.Boolean("Musician Officer Nudged", copy=False)

    # -- lodge clock -------------------------------------------------------
    @api.model
    def _lodge_tz(self):
        get = self.env["ir.config_parameter"].sudo().get_param
        name = (get("elksmusicians.lodge_tz") or get("elks_calendar_publisher.lodge_tz")
                or self.env.company.partner_id.tz or DEFAULT_TZ)
        try:
            return pytz.timezone(name)
        except pytz.UnknownTimeZoneError:
            return pytz.timezone(DEFAULT_TZ)

    @api.model
    def _lodge_today(self):
        return datetime.now(pytz.utc).astimezone(self._lodge_tz()).date()

    @api.depends("date", "time_start", "time_end")
    def _compute_window(self):
        tz = self._lodge_tz()
        for perf in self:
            if not perf.date:
                perf.start_dt = perf.stop_dt = False
                continue
            start = datetime.combine(perf.date, _clock(perf.time_start, 19))
            if not perf.time_end:
                stop = start + timedelta(hours=3)
            else:
                stop = datetime.combine(perf.date, _clock(perf.time_end, 22))
                if stop <= start:          # past midnight, e.g. 9:00 PM – 1:00 AM
                    stop += timedelta(days=1)
            perf.start_dt = tz.localize(start).astimezone(pytz.utc).replace(tzinfo=None)
            perf.stop_dt = tz.localize(stop).astimezone(pytz.utc).replace(tzinfo=None)

    def _compute_act_name(self):
        for perf in self:
            lead = perf.lead_id
            perf.act_name = (lead.musician_band_id.name or lead.band_name or lead.musician_contact_id.name
                             or lead.musician_name or lead.name or "")

    def _when_text(self):
        """'Friday, January 8, 2027' and '6:00 PM – 9:00 PM' in lodge time."""
        self.ensure_one()
        day = "%s, %s %d, %d" % (self.date.strftime("%A"), self.date.strftime("%B"), self.date.day, self.date.year)
        return day, self.time_display or _("time to be set")

    # -- pay ---------------------------------------------------------------
    @api.model
    def _default_amount(self, lead, day):
        if lead.rate_type in STANDARD_RATES:
            return STANDARD_RATES[lead.rate_type]
        if lead.rate_type and lead.specialty_amount:
            return lead.specialty_amount
        if day:
            if day.weekday() == 4:
                return STANDARD_RATES["friday"]
            if day.weekday() < 4:
                return STANDARD_RATES["weeknight"]
        return 0.0

    @api.onchange("date")
    def _onchange_date_amount(self):
        if self.date and not self.amount and self.lead_id:
            self.amount = self._default_amount(self.lead_id, self.date)

    @api.model_create_multi
    def create(self, vals_list):
        perfs = super().create(vals_list)
        for perf, vals in zip(perfs, vals_list):
            if "amount" not in vals:
                perf.amount = self._default_amount(perf.lead_id, perf.date)
        return perfs

    def write(self, vals):
        before = {p.id: tuple(p[k] for k in SCHEDULE_KEYS) for p in self} if set(SCHEDULE_KEYS) & set(vals) else {}
        res = super().write(vals)
        if before and not self.env.context.get("elks_musician_no_reset"):
            moved = self.filtered(lambda p: p.state in ("sent", "confirmed", "declined")
                                  and tuple(p[k] for k in SCHEDULE_KEYS) != before[p.id])
            for perf in moved:
                was = perf.state
                perf.with_context(elks_musician_no_reset=True).write({"state": "draft", "changed": True})
                if was == "confirmed":
                    perf._elks_update_links()
                perf.lead_id.message_post(body=_(
                    "%(day)s changed after the musician saw it (was %(was)s). Send the schedule again so they "
                    "can confirm the new details.", day=perf._when_text()[0], was=dict(STATES)[was]))
        return res
