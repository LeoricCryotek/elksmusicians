import base64

from odoo import _, api, fields, models
from odoo.exceptions import UserError

RATE_TYPES = [
    ("friday", "Friday Night $200"),
    ("weeknight", "Weeknight $150"),
    ("special", "Special Event"),
    ("specialty", "Specialty (approved)"),
]
PLACEHOLDER_SUBJECTS = {"", "musician booking request", "musician booking"}
STANDARD_RATES = {"friday": 200.0, "weeknight": 150.0}

# Fields that, when written, trigger contact matching/creation.
_INTAKE_FIELDS = {"contact_name", "phone", "email_from", "musician_name", "musician_phone", "musician_email", "band_name",
                  "musician_contact_id", "musician_band_id"}


class CrmLead(models.Model):
    _inherit = "crm.lead"

    is_musician_booking = fields.Boolean("Musician Booking", index=True)

    # --- Musician / Band (as written on the sheet) -------------------------
    band_name = fields.Char("Musician Band Name")
    musician_name = fields.Char("Musician Name")
    musician_phone = fields.Char("Musician Phone")
    musician_email = fields.Char("Musician Email")
    musician_contact_id = fields.Many2one(
        "res.partner", "Musician Contact", index=True, tracking=True,
        domain=[("is_company", "=", False)])
    musician_band_id = fields.Many2one(
        "res.partner", "Musician Band Contact", index=True, tracking=True,
        domain=[("is_band", "=", True)])
    musician_band_member_ids = fields.Many2many(
        related="musician_band_id.band_member_ids", string="Musician Band Roster")

    performance_ids = fields.One2many(
        "elks.musician.performance", "lead_id", "Musician Performance Dates", copy=True)
    performance_count = fields.Integer("Musician Performance Count", compute="_compute_performance_count")
    performance_dates_text = fields.Char(
        "Musician Performance Dates (Summary)", compute="_compute_performance_summary", store=True)
    first_performance_date = fields.Date(
        "Musician First Performance", compute="_compute_performance_summary", store=True)

    terms_agreed = fields.Boolean("Musician Agreed to Terms", tracking=True)
    w9_returned = fields.Boolean("Musician W-9 Returned", tracking=True)
    musician_signature = fields.Binary("Musician Signature", copy=False, attachment=True)
    musician_signed_date = fields.Date("Musician Date Signed", copy=False)

    # --- Lodge Officer Verification ----------------------------------------
    rate_type = fields.Selection(RATE_TYPES, "Musician Rate Being Paid", tracking=True)
    specialty_amount = fields.Monetary(
        "Musician Specialty Amount", currency_field="company_currency",
        help="Per-performance amount for a Special Event or an approved Specialty rate.")
    rate_amount = fields.Monetary(
        "Musician Rate per Performance", currency_field="company_currency",
        compute="_compute_rate_amount", store=True)
    rate_total = fields.Monetary(
        "Musician Total Owed", currency_field="company_currency",
        compute="_compute_rate_amount", store=True)
    officer_user_id = fields.Many2one("res.users", "Musician Lodge Officer", copy=False)
    officer_name = fields.Char(
        "Musician Lodge Officer Name", compute="_compute_officer_name", store=True,
        readonly=False, copy=False)
    officer_signature = fields.Binary("Musician Lodge Officer Signature", copy=False, attachment=True)
    officer_date = fields.Date("Musician Officer Date", copy=False)

    musician_notes = fields.Text("Musician Rate Sheet Notes")

    # --- Documents ----------------------------------------------------------
    tax_document_ids = fields.Many2many(
        "ir.attachment", "elks_musician_tax_document_rel", "lead_id", "attachment_id",
        string="Musician 1099 / W-9 Documents", copy=False)
    rate_sheet_attachment_id = fields.Many2one(
        "ir.attachment", "Musician Printed Rate Sheet", copy=False, readonly=True)

    # ------------------------------------------------------------------------
    @api.depends("performance_ids.date")
    def _compute_performance_summary(self):
        for lead in self:
            dates = sorted(d for d in lead.performance_ids.mapped("date") if d)
            lead.first_performance_date = dates[0] if dates else False
            lead.performance_dates_text = ", ".join(
                d.strftime("%a %m/%d/%Y") for d in dates) or False

    @api.depends("performance_ids")
    def _compute_performance_count(self):
        for lead in self:
            lead.performance_count = len(lead.performance_ids)

    @api.depends("rate_type", "specialty_amount", "performance_ids")
    def _compute_rate_amount(self):
        for lead in self:
            rate = STANDARD_RATES.get(lead.rate_type, lead.specialty_amount or 0.0)
            lead.rate_amount = rate if lead.rate_type else 0.0
            lead.rate_total = lead.rate_amount * max(len(lead.performance_ids), 1)

    @api.depends("officer_user_id")
    def _compute_officer_name(self):
        for lead in self:
            if lead.officer_user_id:
                lead.officer_name = lead.officer_user_id.name

    # --- UI helpers ---------------------------------------------------------
    @api.onchange("musician_contact_id")
    def _onchange_musician_contact_id(self):
        contact = self.musician_contact_id
        if contact:
            self.musician_name = contact.name
            self.musician_phone = contact.phone or self.musician_phone
            self.musician_email = contact.email or self.musician_email

    @api.onchange("musician_band_id")
    def _onchange_musician_band_id(self):
        if self.musician_band_id:
            self.band_name = self.musician_band_id.name

    @api.onchange("performance_ids")
    def _onchange_performance_ids_rate(self):
        """Suggest the standard rate from the first performance's weekday."""
        if self.rate_type:
            return
        dates = sorted(d for d in self.performance_ids.mapped("date") if d)
        if dates:
            wd = dates[0].weekday()  # Mon=0 … Fri=4
            if wd == 4:
                self.rate_type = "friday"
            elif wd < 4:
                self.rate_type = "weeknight"

    # --- Contact matching ---------------------------------------------------
    def _elks_musicians_team(self):
        return self.env.ref("elksmusicians.crm_team_musicians", raise_if_not_found=False)

    @api.model_create_multi
    def create(self, vals_list):
        # Anything filed under the Musicians sales team (e.g. from a website
        # form whose Sales Team is "Musicians") is a musician booking.
        team = self._elks_musicians_team()
        for vals in vals_list:
            if team and vals.get("team_id") == team.id:
                vals.setdefault("is_musician_booking", True)
            if vals.get("is_musician_booking"):
                # Musician bookings always live in the Musicians pipeline, even
                # when a website form supplies the website's default team.
                if team:
                    vals["team_id"] = team.id
                vals.setdefault("type", "opportunity")
        leads = super().create(vals_list)
        leads.filtered("is_musician_booking")._elks_sync_musician_contacts()
        return leads

    def write(self, vals):
        team = self._elks_musicians_team()
        if team and vals.get("team_id") == team.id and "is_musician_booking" not in vals:
            vals = dict(vals, is_musician_booking=True)
        res = super().write(vals)
        if not self.env.context.get("elks_musician_syncing") and _INTAKE_FIELDS & set(vals):
            self.filtered("is_musician_booking")._elks_sync_musician_contacts()
        return res

    def _elks_clean_env(self):
        """Env without default_* keys, so CRM defaults (default_type='opportunity',
        default_team_id, ...) don't leak into partners/attachments we create."""
        ctx = {k: v for k, v in self.env.context.items() if not k.startswith("default_")}
        return self.env(context=ctx)

    def _elks_sync_musician_contacts(self):
        """Find-or-create the person (by phone) and band (by name), link them.

        * Person: an already-linked contact wins; otherwise the oldest
          individual contact with the same phone number; otherwise a new one.
        * Band: an already-linked band wins; otherwise an existing band with
          the same name (case-insensitive); otherwise a new company contact.
        * The person is added to the band's members (never removed).
        """
        Partner = self._elks_clean_env()["res.partner"]
        for lead in self:
            vals = {}
            # Website forms use the standard Name/Phone/Email fields; when the
            # Musician fields are blank, the submitter is the musician.
            if not lead.musician_name and not lead.musician_phone and lead.contact_name:
                vals.update({
                    "musician_name": lead.contact_name,
                    "musician_phone": lead.musician_phone or lead.phone,
                    "musician_email": lead.musician_email or lead.email_from,
                })
                lead.with_context(elks_musician_syncing=True).write(vals)
                vals = {}
            person = lead.musician_contact_id
            if not person and (lead.musician_phone or lead.musician_name):
                person = Partner._elks_find_person_by_phone(lead.musician_phone)
                if not person and lead.musician_name:
                    person = Partner.create({
                        "name": lead.musician_name.strip(),
                        "phone": lead.musician_phone,
                        "email": lead.musician_email,
                        "is_musician": True,
                    })
                if person:
                    vals["musician_contact_id"] = person.id
            if person:
                pvals = {}
                if not person.is_musician:
                    pvals["is_musician"] = True
                if lead.musician_phone and not person.phone:
                    pvals["phone"] = lead.musician_phone
                if lead.musician_email and not person.email:
                    pvals["email"] = lead.musician_email
                if pvals:
                    person.write(pvals)
                if not lead.musician_name:
                    vals["musician_name"] = person.name
                if not lead.musician_phone and person.phone:
                    vals["musician_phone"] = person.phone
                if not lead.musician_email and person.email:
                    vals["musician_email"] = person.email

            band = lead.musician_band_id
            if not band and lead.band_name:
                band = Partner._elks_find_band_by_name(lead.band_name)
                if not band:
                    band = Partner.create({
                        "name": lead.band_name.strip(),
                        "is_company": True,
                        "is_band": True,
                    })
                vals["musician_band_id"] = band.id
            if band:
                if not band.is_band:
                    band.is_band = True
                if not lead.band_name:
                    vals["band_name"] = band.name
                if person and person not in band.band_member_ids:
                    band.band_member_ids = [(4, person.id)]

            # Website forms require a Subject; a hidden placeholder subject is
            # replaced with the act's name so the pipeline stays readable.
            act = band.name if band else (person.name if person else False)
            if act and (lead.name or "").strip().lower() in PLACEHOLDER_SUBJECTS:
                vals["name"] = "%s – Musician Booking" % act

            customer = band or person
            if customer and lead.partner_id != customer:
                vals["partner_id"] = customer.id
            if vals:
                lead.with_context(elks_musician_syncing=True).write(vals)

    def action_elks_match_contacts(self):
        self._elks_sync_musician_contacts()
        return True

    # --- Printing -----------------------------------------------------------
    def action_print_rate_sheet(self):
        """Render the rate sheet, file the PDF on the booking and band, download it."""
        self.ensure_one()
        if not self.is_musician_booking:
            raise UserError(_("This opportunity is not a musician booking."))
        report = self.env.ref("elksmusicians.action_report_musician_rate_sheet")
        pdf, _fmt = self.env["ir.actions.report"]._render_qweb_pdf(report, self.ids)
        act_name = self.band_name or self.musician_name or self.name
        when = self.first_performance_date.strftime("%Y-%m-%d") if self.first_performance_date \
            else fields.Date.context_today(self).strftime("%Y-%m-%d")
        filename = "Musicians Rate Sheet - %s - %s.pdf" % (act_name, when)
        datas = base64.b64encode(pdf)
        Attachment = self._elks_clean_env()["ir.attachment"]
        attachment = Attachment.create({
            "name": filename, "datas": datas, "mimetype": "application/pdf",
            "res_model": "crm.lead", "res_id": self.id,
        })
        for partner in (self.musician_band_id | self.musician_contact_id)[:1]:
            Attachment.create({
                "name": filename, "datas": datas, "mimetype": "application/pdf",
                "res_model": "res.partner", "res_id": partner.id,
            })
        self.rate_sheet_attachment_id = attachment
        self.message_post(
            body=_("Musicians Rate Sheet printed and filed."),
            attachment_ids=attachment.ids)
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % attachment.id,
            "target": "self",
        }
