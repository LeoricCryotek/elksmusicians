{
    "name": "Elks Musicians (CRM)",
    "summary": "Musicians Rate Sheet on CRM: band/musician contacts with phone "
               "matching, printable rate sheet, 1099/W-9 attachments",
    "description": """
Lewiston Elks Lodge #896 — Musicians Rate Sheet
================================================
* Captures every field of the lodge Musicians Rate Sheet on a CRM opportunity.
* Creates/links a person contact and a band contact; the person is added as a
  band member. People are matched by phone number, so one musician can belong
  to many bands without duplicate contacts.
* Prints the rate sheet with the record's data and files the PDF on the
  opportunity and the band contact.
* Holds 1099 / W-9 documents on the booking and rolls them up on the contacts.
""",
    "category": "Sales/CRM",
    "version": "19.0.1.2.1",
    "author": "Lewiston Elks Lodge #896",
    "license": "LGPL-3",
    "depends": ["crm", "mail", "contacts", "website_crm"],
    "data": [
        "security/ir.model.access.csv",
        "data/crm_data.xml",
        "data/website_form_data.xml",
        "report/rate_sheet_report.xml",
        "views/res_partner_views.xml",
        "views/crm_lead_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "website.website_builder_assets": [
            "elksmusicians/static/src/js/musician_form_editor.js",
        ],
    },
    "installable": True,
    "application": False,
}
