from odoo import api, models

# Virtual entry id for the website form "Action" dropdown. Negative so it can
# never collide with a real ir.model id; must match the JS constant.
MUSICIAN_FORM_ID = -896
MUSICIAN_FORM_KEY = "elks_musician_registration"


class IrModel(models.Model):
    _inherit = "ir.model"

    @api.model
    def get_compatible_form_models(self):
        """Add "Musician Registration" to the website form builder's Action list.

        It targets crm.lead like "Create an Opportunity", but loads the
        musician field set (static/src/js/musician_form_editor.js).
        """
        res = super().get_compatible_form_models()
        if any(m.get("model") == "crm.lead" for m in res):
            res.append({
                "id": MUSICIAN_FORM_ID,
                "model": "crm.lead",
                "name": "Lead/Opportunity",
                "website_form_label": "Musician Registration",
                "website_form_key": MUSICIAN_FORM_KEY,
            })
        return res
