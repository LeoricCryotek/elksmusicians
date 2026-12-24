"""What a musician's answer does: confirm publishes the gig (lodge calendar, Events booking, draft PO),
decline or cancel takes it back down. Everything runs as sudo so the public confirm page works without a login,
and every step is best effort: a calendar or purchase hiccup never loses the musician's answer."""
import logging
from urllib.parse import urlparse

from odoo import _, fields, models

_logger = logging.getLogger(__name__)


class MusicianPerformancePublish(models.Model):
    _inherit = "elks.musician.performance"

    # -- answers -----------------------------------------------------------
    def _elks_respond(self, answer, note=None, by_musician=True):
        """answer: 'confirm' or 'decline'. Returns the lines that changed."""
        todo = self.sudo().filtered(lambda p: p.state in (("sent", "declined") if answer == "confirm"
                                                          else ("sent", "confirmed")))
        if answer == "confirm":      # someone else may have been given the date since they declined
            todo = todo.filtered(lambda p: not p._elks_conflicts())
        if not todo:
            return todo
        now = fields.Datetime.now()
        for perf in todo:
            perf.with_context(elks_musician_no_reset=True).write({
                "state": "confirmed" if answer == "confirm" else "declined",
                "response_date": now, "response_note": note or False, "changed": False})
            if answer == "confirm":
                perf._elks_publish()
            else:
                perf._elks_unpublish(_("the musician can't make it"))
        for lead in todo.lead_id:
            lines = todo.filtered(lambda p: p.lead_id == lead)
            lead._elks_after_answer(lines, answer, note, by_musician)
        return todo

    def action_elks_mark_confirmed(self):
        """Officer confirms by hand (the musician said yes by phone or in person)."""
        self.filtered(lambda p: p.state == "draft").with_context(elks_musician_no_reset=True).write({"state": "sent"})
        self._elks_respond("confirm", note=_("Confirmed by %s", self.env.user.name), by_musician=False)
        return True

    def action_elks_cancel(self):
        """The lodge cancels the gig: take it off the calendar, cancel the PO, tell the musician."""
        for perf in self.sudo().filtered(lambda p: p.state != "canceled"):
            told = perf.state in ("sent", "confirmed")
            perf.with_context(elks_musician_no_reset=True).write({"state": "canceled", "changed": False})
            perf._elks_unpublish(_("the lodge canceled it"))
            if told:
                perf.lead_id._elks_mail_musician("canceled", perf)
        return True

    # -- publishing --------------------------------------------------------
    def _elks_title(self):
        return _("Live Music with %s", self.act_name) if self.act_name else _("Live Music")

    def _elks_cal_user(self):
        settings = self.env["elks.lodge.settings"].sudo().search([], limit=1) \
            if "elks.lodge.settings" in self.env else False
        user = settings and "x_event_calendar_user_id" in settings._fields and settings.x_event_calendar_user_id
        return user or self.env["res.users"]

    def _elks_publish(self):
        for perf in self.sudo():
            for step in (perf._elks_publish_calendar, perf._elks_publish_task, perf._elks_publish_po):
                try:
                    with self.env.cr.savepoint():
                        step()
                except Exception as e:  # noqa: BLE001 - keep the answer, tell the officer
                    _logger.warning("Musician publish step %s failed for %s: %s", step.__name__, perf.id, e)
                    perf.lead_id.message_post(body=_("Could not finish %(step)s for %(day)s: %(err)s",
                                                     step=step.__name__.replace("_elks_publish_", ""),
                                                     day=perf._when_text()[0], err=e))
            perf._elks_fix_times()

    def _elks_calendar_vals(self):
        get = self.env["ir.config_parameter"].sudo().get_param
        vals = {"name": self._elks_title(), "start": self.start_dt, "stop": self.stop_dt, "allday": False,
                "show_as": "busy", "location": get("elksmusicians.location") or "Elks Lounge",
                "description": _("%(act)s performing. Booking: %(lead)s", act=self.act_name, lead=self.lead_id.name)}
        return vals

    def _elks_publish_calendar(self):
        Cal = self.env["calendar.event"].sudo().with_context(no_mail_to_attendees=True, dont_notify=True,
                                                              mail_create_nosubscribe=True)
        vals = self._elks_calendar_vals()
        ev = self.calendar_event_id.with_context(active_test=False)
        if ev:
            ev.with_context(no_mail_to_attendees=True, dont_notify=True).write(dict(vals, active=True))
            return
        user = self._elks_cal_user()
        partners = (user.partner_id | self.env.company.partner_id)
        vals.update({"partner_ids": [(6, 0, partners.ids)], "privacy": "public"})
        if user:
            vals["user_id"] = user.id
        if "elks_is_lodge_event" in Cal._fields:
            vals["elks_is_lodge_event"] = True
        self.calendar_event_id = Cal.create(vals)

    def _elks_publish_task(self):
        Task = self.env["project.task"].sudo()
        if "x_is_elks_event" not in Task._fields:
            return
        settings = self.env["elks.lodge.settings"].sudo().search([], limit=1)
        project = settings.x_event_project_id if settings else False
        if not project:
            return
        stage = self.env["project.task.type"].sudo().search([("project_ids", "in", project.id), ("name", "=", "Booked")],
                                                            limit=1)
        vals = {"name": self._elks_title(), "x_event_date": self.date, "x_event_start_time": self.time_start or 19.0,
                "x_event_end_time": self.time_end or ((self.time_start or 19.0) + 3),
                "x_event_description": _("Live music in the lounge with %s.", self.act_name)}
        if stage:
            vals["stage_id"] = stage.id
        if self.task_id:
            self.task_id.with_context(mail_notrack=True).write(vals)
            return
        committee = self.env["elks.committee"].sudo().search([("name", "=ilike", "music")], limit=1) \
            if "elks.committee" in self.env else False
        vals.update({"project_id": project.id, "x_is_elks_event": True,
                     "partner_id": (self.lead_id.musician_band_id or self.lead_id.musician_contact_id).id or False,
                     "user_ids": [(6, 0, (self.lead_id.user_id or self.lead_id.officer_user_id).ids)],
                     "x_calendar_event_id": self.calendar_event_id.id or False})
        if committee:
            vals["x_event_committee_id"] = committee.id
        self.task_id = Task.with_context(mail_create_nolog=True).create(vals)
        if self.calendar_event_id and "x_event_task_id" in self.calendar_event_id._fields:
            self.calendar_event_id.x_event_task_id = self.task_id

    def _elks_pay_product(self):
        Product = self.env["product.product"].sudo()
        pid = self.env["ir.config_parameter"].sudo().get_param("elksmusicians.pay_product_id")
        product = Product.browse(int(pid)).exists() if pid and pid.isdigit() else Product
        return product or Product.search([("name", "=", "Miscellaneous House Purchase")], limit=1)

    def _elks_po_line_vals(self, product):
        name = _("Live music, %(day)s %(date)s (%(act)s)", day=self.date.strftime("%A"),
                 date=self.date.strftime("%m/%d/%Y"), act=self.act_name)
        return {"product_id": product.id, "name": name, "product_qty": 1.0, "price_unit": self.amount,
                "date_planned": self.start_dt}

    def _elks_publish_po(self):
        if "purchase.order" not in self.env or not self.amount:
            return
        partner = self.lead_id.musician_band_id or self.lead_id.musician_contact_id
        product = self._elks_pay_product()
        if not partner or not product:
            self.lead_id.message_post(body=_("No purchase order made for %s: set the band or musician contact and "
                                             "the musician pay product.", self._when_text()[0]))
            return
        po = self.purchase_id
        if po and po.state == "cancel":
            po = self.env["purchase.order"]
        if po:
            self._elks_update_po()
            return
        self.purchase_id = self.env["purchase.order"].sudo().create({
            "partner_id": partner.id, "origin": self.lead_id.name, "date_planned": self.start_dt,
            "user_id": (self.lead_id.user_id or self.lead_id.officer_user_id).id or False,
            "order_line": [(0, 0, self._elks_po_line_vals(product))]})

    def _elks_update_po(self):
        po = self.purchase_id
        if not po or po.state == "cancel":
            return
        if po.state not in ("draft", "sent"):
            self.lead_id.message_post(body=_("%(po)s is already approved: update it by hand to %(amt)s for %(day)s.",
                                             po=po.name, amt=self.amount, day=self._when_text()[0]))
            return
        line = po.order_line[:1]
        vals = self._elks_po_line_vals(line.product_id or self._elks_pay_product())
        po.write({"date_planned": self.start_dt})
        if line:
            line.write(vals)

    def _elks_update_links(self):
        """A confirmed gig changed: move the calendar entry, booking and PO to the new details."""
        for perf in self.sudo():
            if perf.calendar_event_id:
                perf._elks_publish_calendar()
            if perf.task_id:
                perf._elks_publish_task()
            perf._elks_update_po()
            perf._elks_fix_times()

    def _elks_fix_times(self):
        """The Events module turns its times into UTC with the signed-in user's zone; the public confirm page has
        no user, so set the lodge-time window ourselves on the calendar entry, the booking and its listing."""
        for perf in self.sudo().filtered("start_dt"):
            task = perf.task_id
            if task and "date_deadline" in task._fields:
                task.with_context(_evt_dt_sync=True, _marketing_sync=True).write({"date_deadline": perf.start_dt})
            if perf.calendar_event_id:
                perf.calendar_event_id.with_context(no_mail_to_attendees=True, dont_notify=True).write(
                    {"start": perf.start_dt, "stop": perf.stop_dt})
            listing = task and "x_marketing_event_id" in task._fields and task.x_marketing_event_id
            if listing:
                listing.write({"date_begin": perf.start_dt, "date_end": perf.stop_dt,
                               "date_tz": perf._lodge_tz().zone})

    def _elks_unpublish(self, why):
        for perf in self.sudo():
            notes = []
            if perf.calendar_event_id.active:
                perf.calendar_event_id.with_context(no_mail_to_attendees=True, dont_notify=True).active = False
                notes.append(_("calendar entry removed"))
            task = perf.task_id
            if task:
                stage = self.env["project.task.type"].sudo().search(
                    [("project_ids", "in", task.project_id.id), ("name", "=", "Cancelled")], limit=1)
                if stage and task.stage_id != stage:
                    task.stage_id = stage
                listing = "x_marketing_event_id" in task._fields and task.x_marketing_event_id
                if listing and listing.active:
                    listing.active = False
                notes.append(_("booking %s canceled", task.name))
            po = perf.purchase_id
            if po and po.state in ("draft", "sent"):
                po.button_cancel()
                notes.append(_("%s canceled", po.name))
            elif po and po.state != "cancel":
                notes.append(_("%s is already approved: cancel or void it by hand", po.name))
            if notes:
                perf.lead_id.message_post(body=_("%(day)s off the schedule (%(why)s): %(what)s.",
                                                 day=perf._when_text()[0], why=why, what=", ".join(notes)))

    # -- calendar file for the musician ------------------------------------
    def _elks_where(self):
        get = self.env["ir.config_parameter"].sudo().get_param
        company = self.env.company.partner_id
        addr = ", ".join(x for x in (company.name, company.street, company.city,
                                     " ".join(y for y in (company.state_id.code, company.zip) if y)) if x)
        return "%s, %s" % (get("elksmusicians.location") or "Elks Lounge", addr) if addr else \
            (get("elksmusicians.location") or "Elks Lounge")

    def _elks_ics(self):
        def esc(text):
            return (text or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
        fmt = "%Y%m%dT%H%M%SZ"
        host = urlparse(self.get_base_url()).hostname or "elks"
        rows = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Lewiston Elks Lodge 896//Musicians//EN", "METHOD:PUBLISH"]
        for perf in self.filtered("start_dt"):
            rows += ["BEGIN:VEVENT", "UID:elks-musician-%s@%s" % (perf.id, host),
                     "DTSTAMP:" + fields.Datetime.now().strftime(fmt), "DTSTART:" + perf.start_dt.strftime(fmt),
                     "DTEND:" + perf.stop_dt.strftime(fmt), "SUMMARY:" + esc(_("Performing at the Lewiston Elks Lodge")),
                     "LOCATION:" + esc(perf._elks_where()), "END:VEVENT"]
        rows.append("END:VCALENDAR")
        return ("\r\n".join(rows) + "\r\n").encode()
