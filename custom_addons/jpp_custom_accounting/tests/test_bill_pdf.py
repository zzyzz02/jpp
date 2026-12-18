import io

from PIL import Image

from odoo.tests import TransactionCase, tagged
from odoo.tools import pdf


@tagged('post_install', '-at_install')
class TestBillPdf(TransactionCase):

    def test_bill_pdf_attachments_and_bank(self):
        png = io.BytesIO()
        Image.new('RGB', (200, 100), 'red').save(png, 'PNG')
        partner = self.env['res.partner'].create({'name': 'Vendor X'})
        bank = self.env['res.partner.bank'].create({
            'partner_id': partner.id, 'account_number': '1234567890', 'bank_name': 'BCA', 'allow_out_payment': True,
        })
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': partner.id, 'partner_bank_id': bank.id, 'invoice_date': '2026-12-18',
            'invoice_line_ids': [(0, 0, {'name': 'x', 'quantity': 1, 'price_unit': 100})],
        })
        report = self.env['ir.actions.report'].with_context(force_report_rendering=True)

        html = report._render_qweb_html('account.account_invoices', bill.ids)[0].decode()
        self.assertIn('1234567890', html)

        base_pdf = report._render_qweb_pdf('account.account_invoices', bill.ids)[0]
        n0 = len(pdf.PdfFileReader(io.BytesIO(base_pdf)).pages)
        for name, raw, mimetype in [
            ('a.png', png.getvalue(), 'image/png'),
            ('b.png', png.getvalue(), 'image/png'),
            ('c.pdf', base_pdf, 'application/pdf'),
            ('d.txt', b'ignored', 'text/plain'),
            ('e.pdf', b'corrupt', 'application/pdf'),
        ]:
            self.env['ir.attachment'].create({
                'name': name, 'raw': raw, 'mimetype': mimetype, 'res_model': 'account.move', 'res_id': bill.id,
            })
        out = report._render_qweb_pdf('account.account_invoices', bill.ids)[0]
        # bill + 1 page per image + all pages of c.pdf; txt & corrupt pdf skipped
        self.assertEqual(len(pdf.PdfFileReader(io.BytesIO(out)).pages), n0 + 2 + n0)
