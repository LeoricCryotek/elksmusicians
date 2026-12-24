"""Public musician schedule page: /musician/schedule/<token>. Anyone with the link can see that booking's dates
and confirm or decline them, no login. Opening the page changes nothing (mail scanners open links); only the
buttons, which POST with the CSRF token, record an answer."""
from odoo import http
from odoo.http import request
from odoo.tools import consteq


class MusicianSchedule(http.Controller):

    def _lead(self, token):
        if not token or len(token) < 20:
            return None
        lead = request.env["crm.lead"].sudo().search([("musician_access_token", "=", token)], limit=1)
        return lead if lead and consteq(lead.musician_access_token, token) else None

    def _lines(self, lead):
        today = request.env["elks.musician.performance"].sudo()._lodge_today()
        return lead.performance_ids.filtered(lambda p: p.date and p.date >= today and p.state != "draft")

    @http.route("/musician/schedule/<string:token>", type="http", auth="public", website=True, sitemap=False)
    def schedule(self, token, done=None, **kw):
        lead = self._lead(token)
        if not lead:
            return request.not_found()
        perf = request.env["elks.musician.performance"].sudo()
        return request.render("elksmusicians.musician_schedule_page", {
            "lead": lead, "lines": self._lines(lead), "token": token, "done": done,
            "tz_label": perf._lodge_tz().zone, "where": perf._elks_where(),
            "greeting": lead.musician_contact_id.name or lead.musician_name or lead.band_name or ""})

    @http.route("/musician/schedule/<string:token>/answer", type="http", auth="public", website=True,
                methods=["POST"], sitemap=False)
    def answer(self, token, answer=None, line_id=None, note=None, **kw):
        lead = self._lead(token)
        if not lead or answer not in ("confirm", "decline"):
            return request.not_found()
        lines = self._lines(lead)
        if line_id and line_id != "all":
            lines = lines.filtered(lambda p: str(p.id) == line_id)
        done = lines._elks_respond(answer, note=(note or "").strip()[:1000] or None)
        if not done and answer == "confirm" and any(l.sudo()._elks_conflicts() for l in lines):
            return request.redirect("/musician/schedule/%s?done=taken" % token)
        return request.redirect("/musician/schedule/%s?done=%s" % (token, answer if done else "none"))
