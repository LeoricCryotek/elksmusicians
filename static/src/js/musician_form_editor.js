import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { patch } from "@web/core/utils/patch";
import { SelectAction } from "@website/builder/plugins/form/form_option_plugin";

// Must match MUSICIAN_FORM_ID / MUSICIAN_FORM_KEY in models/ir_model.py
const MUSICIAN_FORM_ID = -896;
const MUSICIAN_FORM_KEY = "elks_musician_registration";


registry.category("website.form_editor_actions").add(MUSICIAN_FORM_KEY, {
    formFields: [
        {
            type: "char",
            required: true,
            name: "contact_name",
            fillWith: "name",
            string: _t("Your Name"),
        },
        {
            type: "tel",
            required: true,
            name: "phone",
            fillWith: "phone",
            string: _t("Phone Number"),
        },
        {
            type: "email",
            required: true,
            name: "email_from",
            fillWith: "email",
            string: _t("Your Email"),
        },
        {
            type: "char",
            name: "band_name",
            string: _t("Band Name"),
            placeholder: _t("Leave blank for a solo act"),
        },
        {
            type: "char",
            name: "musician_name",
            string: _t("Musician Name"),
            placeholder: _t("Only if different from you"),
        },
        {
            type: "tel",
            name: "musician_phone",
            string: _t("Musician Phone"),
        },
        {
            type: "email",
            name: "musician_email",
            string: _t("Musician Email"),
        },
        {
            type: "text",
            name: "musician_notes",
            string: _t("Requested Date(s) & Notes"),
        },
        {
            type: "many2many",
            relation: "ir.attachment",
            name: "tax_document_ids",
            string: _t("W-9"),
        },
        {
            type: "boolean",
            name: "w9_returned",
            string: _t("I have completed and returned a W-9 to the Front Office"),
        },
        {
            type: "boolean",
            required: true,
            name: "terms_agreed",
            string: _t("I have read and agree to the Terms of Performance"),
        },
        {
            // Required by crm.lead; hidden with a placeholder the module
            // replaces with "<Band> – Musician Booking".
            type: "char",
            modelRequired: true,
            hidden: true,
            name: "name",
            value: "Musician Booking Request",
            string: _t("Subject"),
        },
        {
            // Marks the opportunity as a musician booking (→ Musicians team).
            type: "hidden",
            dnone: true,
            name: "is_musician_booking",
            value: "1",
            string: _t("Musician Booking"),
        },
    ],
});

// The Action dropdown identifies the selected entry by model name, and both
// "Create an Opportunity" and "Musician Registration" target crm.lead.
// Remember which one was picked on the form element so the dropdown shows it.
patch(SelectAction.prototype, {
    apply(params) {
        super.apply(params);
        if (!params.loadResult) {
            return;
        }
        const el = params.editingElement;
        if (parseInt(params.value) === MUSICIAN_FORM_ID) {
            el.dataset.elksForm = "musician";
        } else {
            delete el.dataset.elksForm;
        }
    },
    isApplied(params) {
        const el = params.editingElement;
        const isMusician = el.dataset.elksForm === "musician" && el.dataset.model_name === "crm.lead";
        if (parseInt(params.value) === MUSICIAN_FORM_ID) {
            return isMusician;
        }
        if (isMusician) {
            return false;
        }
        return super.isApplied(params);
    },
});
