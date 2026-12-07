import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";
import { getReportUrl } from "@web/webclient/actions/reports/utils";
import { PdfOptionsModal } from "./PdfOptionsModal";

let iframeForReport;

function printPdf(url, callback) {
    let iframe = iframeForReport;
    if (!iframe) {
        iframe = iframeForReport = document.createElement("iframe");
        iframe.className = "pdfIframe";
        iframe.style.display = "none";
        document.body.appendChild(iframe);
        iframe.onload = () => {
            setTimeout(() => {
                iframe.focus();
                iframe.contentWindow.print();
                callback();
            }, 1);
        };
    }
    iframe.src = url;
}

let engineStateProm;

registry
    .category("ir.actions.report handlers")
    .add("pdf_report_options_handler", async function (action, options, env) {
        let { default_print_option, report_type } = action;
        if (!report_type?.startsWith("qweb-pdf") || default_print_option === "download") {
            return false;
        }
        if (!default_print_option) {
            let removeDialog;
            default_print_option = await new Promise((resolve) => {
                removeDialog = env.services.dialog.add(
                    PdfOptionsModal,
                    { onSelectOption: resolve },
                    { onClose: () => resolve("close") }
                );
            });
            removeDialog();
            if (default_print_option === "close") {
                return true;
            }
            if (default_print_option === "download") {
                return false;
            }
        }

        engineStateProm ||= rpc("/report/get_pdf_engine_state", {});
        if (!["upgrade", "ok"].includes(await engineStateProm)) {
            // ponytail: fall back to core flow, which shows engine message + html report
            return false;
        }
        const url = getReportUrl(action, "pdf");
        if (default_print_option === "print") {
            env.services.ui.block();
            printPdf(url, () => env.services.ui.unblock());
        } else if (default_print_option === "open") {
            window.open(url);
        }
        return true;
    });
