import { _t } from "@web/core/l10n/translation";
import { Dialog } from "@web/core/dialog/dialog";
import { Component, useProps } from "@odoo/owl";

export class PdfOptionsModal extends Component {
    static template = "report_pdf_options.ButtonOptions";
    static components = { Dialog };
    props = useProps();

    setup() {
        this.title = _t("What do you want to do?");
    }

    executePdfAction(option) {
        this.props.onSelectOption(option);
    }
}
