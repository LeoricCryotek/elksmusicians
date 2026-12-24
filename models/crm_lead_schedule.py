"""Booking side of the musician schedule: one private link per booking (no login), the emails the musician gets
(every one copied to the secretary and logged on the booking), and the daily reminders."""
import uuid

from odoo import _, api, fields, models
from odoo.exceptions import UserError

DEFAULT_SECRETARY = "Secretary@LewistonElks896.com"
SUBJECTS = {
    "schedule": "Please confirm your performance schedule at the Lewiston Elks Lodge",
    "confirmed": "Confirmed: your performance at the Lewiston Elks Lodge",
    "declined": "We got your answer: performance at the Lewiston Elks Lodge",
    "canceled": "Canceled: your performance at the Lewiston Elks Lodge",
    "reminder": "Reminder: you're playing at the Lewiston Elks Lodge",
}


class CrmLeadSchedule(models.Model):
    _inherit = "crm.lead"

    musician_access_token = fields.Char("Musician Link Token", copy=False, groups="base.group_user")
    musician_schedule_url = fields.Char("Musician Confirm Link", compute="_compute_musician_schedule_url")
    musician_unsent_count = fields.Integer("Musician Dates Not Sent", compute="_compute_musician_counts")
    musician_waiting_count = fields.Integer("Musician Dates Waiting", compute="_compute_musician_counts")

    def _compute_musician_schedule_url(self):
        base = self.get_base_url() if self else ""
        for lead in self:
            token = lead.sudo().musician_access_token
            lead.musician_schedule_url = token and "%s/musician/schedule/%s" % (base, token) or False

    @api.depends("performance_ids.state")
    def _compute_musician_counts(self):
        for lead in self:
            lead.musician_unsent_count = len(lead.performance_ids.filtered(lambda p: p.state == "draft"))
            lead.musician_waiting_count = len(lead.performance_ids.filtered(lambda p: p.state == "sent"))

    def _elks_token(self):
        self.ensure_one()
        lead = self.sudo()
        if not lead.musician_access_token:
            lead.musician_access_token = uuid.uuid4().hex
        return lead.musician_access_token

    def _elks_musician_email(self):
        return self.musician_email or self.musician_contact_id.email or self.musician_band_id.email

    @api.model
    def _elks_secretary_email(self):
        return self.env["ir.config_parameter"].sudo().get_param("elksmusicians.secretary_email") or DEFAULT_SECRETARY

    # -- mail --------------------------------------------------------------
    def _elks_mail_musician(self, kind, lines, note=None, attach_ics=False):
        """Email the musician, copy the secretary, and log it on the booking's chatter."""
        self.ensure_one()
        lead = self.sudo()
        to = lead._elks_musician_email()
        if not to:
            lead.message_post(body=_("No email for the musician: the %s email was not sent.", kind))
            return False
        Perf = self.env["elks.musician.performance"]
        values = {"lead": lead, "kind": kind, "lines": lines, "note": note, "url": "%s/musician/schedule/%s" % (
            lead.get_base_url(), lead._elks_token()), "tz_label": Perf._lodge_tz().zone,
            "company": lead.company_id or self.env.company, "total": sum(lines.mapped("amount")),
            "greeting": lead.musician_contact_id.name or lead.musician_name or lead.band_name or _("there")}
        body = self.env["ir.qweb"]._render("elksmusicians.mail_musician_schedule", values)
        company = values["company"]
        secretary = self._elks_secretary_email()
        vals = {"subject": SUBJECTS[kind], "body_html": body, "email_to": to, "email_cc": secretary,
                "email_from": company.email_formatted or secretary, "reply_to": secretary,
                "model": "crm.lead", "res_id": lead.id, "message_type": "email_outgoing",
                "author_id": company.partner_id.id, "auto_delete": False}
        if attach_ics:
            ics = lines._elks_ics()
            vals["attachment_ids"] = [(0, 0, {"name": "Elks performance.ics", "raw": ics,
                                               "mimetype": "text/calendar", "res_model": "crm.lead",
                                               "res_id": lead.id})]
        mail = self.env["mail.mail"].sudo().create(vals)
        mail.send()
        return mail

    def action_send_musician_schedule(self):
        """Send the musician every upcoming date not sent yet (new ones and changed ones), with the confirm link."""
        self.ensure_one()
        if not self._elks_musician_email():
            raise UserError(_("Add the musician's email first (Musician Rate Sheet tab)."))
        today = self.env["elks.musician.performance"]._lodge_today()
        lines = self.performance_ids.filtered(lambda p: p.state == "draft" and p.date and p.date >= today)
        if not lines:
            raise UserError(_("Every upcoming date has already been sent. Add a date, or change one, to send again."))
        clash = [m for m in (p._elks_conflict_text() for p in lines) if m]
        if clash:
            raise UserError("\n\n".join(clash))
        twice = lines.mapped("date")
        if len(twice) != len(set(twice)):
            raise UserError(_("Two of these dates are the same day. A date goes to one musician at a time."))
        missing = lines.filtered(lambda p: not p.time_start)
        if missing:
            raise UserError(_("Set the start time on %s first.", ", ".join(p._when_text()[0] for p in missing)))
        lines.with_context(elks_musician_no_reset=True).write({"state": "sent", "sent_date": fields.Datetime.now()})
        self._elks_mail_musician("schedule", lines)
        lines.with_context(elks_musician_no_reset=True).write({"changed": False})
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "type": "success", "title": _("Schedule sent"), "next": {"type": "ir.actions.act_window_close"},
            "message": _("%(n)s date(s) emailed to %(to)s, copy to %(sec)s.", n=len(lines),
                         to=self._elks_musician_email(), sec=self._elks_secretary_email())}}

    def action_copy_musician_link(self):
        self._elks_token()
        return True

    def _elks_after_answer(self, lines, answer, note, by_musician):
        lead = self.sudo()
        days = ", ".join(p._when_text()[0] for p in lines)
        who = _("The musician") if by_musician else self.env.user.name
        if answer == "confirm":
            lead.message_post(body=_("%(who)s confirmed %(days)s. On the lodge calendar, booked and a draft "
                                     "purchase order made.", who=who, days=days))
            lead._elks_mail_musician("confirmed", lines, attach_ics=True)
        else:
            lead.message_post(body=_("%(who)s can't make %(days)s.%(note)s", who=who, days=days,
                                     note=note and " " + _("Note: %s", note) or ""))
            lead._elks_mail_musician("declined", lines, note=note)
            officer = lead.user_id or lead.officer_user_id
            if officer:
                lead.activity_schedule("mail.mail_activity_data_todo", user_id=officer.id,
                                       summary=_("Rebook %s", days),
                                       note=_("The musician can't make it. Find another act or another date."))

    # -- reminders ---------------------------------------------------------
    @api.model
    def _cron_musician_reminders(self):
        Perf = self.env["elks.musician.performance"].sudo()
        today = Perf._lodge_today()
        soon = Perf.search([("state", "in", ("sent", "confirmed")), ("date", ">=", today),
                            ("date", "<=", fields.Date.add(today, days=7))])
        for perf in soon:
            days = (perf.date - today).days
            lead = perf.lead_id
            if perf.state == "confirmed":
                if days <= 1 and not perf.reminder_day_sent:
                    perf.write({"reminder_day_sent": True, "reminder_week_sent": True})
                    lead._elks_mail_musician("reminder", perf)
                elif days >= 2 and not perf.reminder_week_sent and perf.response_date \
                        and perf.response_date < fields.Datetime.subtract(fields.Datetime.now(), days=1):
                    perf.reminder_week_sent = True
                    lead._elks_mail_musician("reminder", perf)
            elif not perf.nudge_sent:
                perf.nudge_sent = True
                officer = lead.user_id or lead.officer_user_id
                if officer:
                    lead.activity_schedule("mail.mail_activity_data_todo", user_id=officer.id,
                                           summary=_("No answer yet for %s", perf._when_text()[0]),
                                           note=_("The musician hasn't confirmed. Call them or resend the schedule."))
