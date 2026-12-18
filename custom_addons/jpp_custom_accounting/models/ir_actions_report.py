import io
import logging

from odoo import models
from odoo.tools import pdf

_logger = logging.getLogger(__name__)


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _render_qweb_pdf_prepare_streams(self, report_ref, data, res_ids=None):
        streams = super()._render_qweb_pdf_prepare_streams(report_ref, data, res_ids=res_ids)
        # html engine returns markup, not a dict
        if not isinstance(streams, dict) or not self._is_invoice_report(report_ref):
            return streams

        bills = self.env['account.move'].browse(
            [rid for rid in streams if rid]
        ).filtered(lambda m: m.move_type in ('in_invoice', 'in_refund'))
        for bill in bills:
            vals = streams[bill.id]
            if not vals.get('stream'):
                continue
            exclude = (vals.get('attachment') or self.env['ir.attachment']) | bill.invoice_pdf_report_id
            attachments = self.env['ir.attachment'].search([
                ('res_model', '=', 'account.move'),
                ('res_id', '=', bill.id),
                ('id', 'not in', exclude.ids),
                '|', ('mimetype', '=', 'application/pdf'),
                '&', ('mimetype', '=like', 'image/%'), ('mimetype', '!=', 'image/svg+xml'),
            ], order='id')
            if attachments:
                vals['stream'] = self._jpp_append_attachments(vals['stream'], attachments)
        return streams

    def _jpp_append_attachments(self, stream, attachments):
        """Image -> 1 page each, PDF -> all pages. Unreadable files are skipped."""
        writer = pdf.PdfFileWriter()
        writer.append_pages_from_reader(pdf.PdfFileReader(stream, strict=False))
        for att in attachments:
            try:
                att_stream = pdf.to_pdf_stream(att)
                if att_stream:
                    writer.append_pages_from_reader(pdf.PdfFileReader(att_stream, strict=False))
            except Exception:  # noqa: BLE001 - corrupt/encrypted file must not block the bill print
                _logger.warning("Skip attachment %s on bill PDF", att.id, exc_info=True)
        out = io.BytesIO()
        writer.write(out)
        stream.close()
        return out
