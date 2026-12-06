from odoo import api, fields, models


def float_to_time(value):
    if value is False or value is None:
        return ""
    hours = int(value) % 24
    minutes = int(round((value - int(value)) * 60))
    if minutes == 60:
        hours, minutes = (hours + 1) % 24, 0
    suffix = "AM" if hours < 12 else "PM"
    h12 = hours % 12 or 12
    return "%d:%02d %s" % (h12, minutes, suffix)


class MusicianPerformance(models.Model):
    _name = "elks.musician.performance"
    _description = "Musician Performance Date"
    _order = "date, time_start, id"

    lead_id = fields.Many2one("crm.lead", "Musician Booking", required=True, ondelete="cascade", index=True)
    date = fields.Date("Musician Performance Date", required=True)
    time_start = fields.Float("Musician Start Time")
    time_end = fields.Float("Musician End Time")
    weekday = fields.Char(compute="_compute_display", string="Musician Day")
    time_display = fields.Char(compute="_compute_display", string="Musician Time")

    @api.depends("date", "time_start", "time_end")
    def _compute_display(self):
        for perf in self:
            perf.weekday = perf.date.strftime("%A") if perf.date else ""
            start, end = float_to_time(perf.time_start), float_to_time(perf.time_end)
            if perf.time_start and perf.time_end:
                perf.time_display = "%s – %s" % (start, end)
            else:
                perf.time_display = start if perf.time_start else ""
