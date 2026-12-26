"""PDF sale receipt template for customer email delivery."""
from decimal import Decimal
from html import escape
from io import BytesIO

from django.utils import timezone
from reportlab.graphics.shapes import Circle, Drawing, Ellipse, Line, Polygon
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


class ReceiptGenerator:
    """Build a printable sale receipt PDF without saving a temporary file."""

    page_width, page_height = A4
    margin = 42
    currency = 'KES'

    BRAND_BLUE = colors.HexColor('#00509e')
    TABLE_BLUE = colors.HexColor('#1c5d99')
    TEAL = colors.HexColor('#1d8a88')
    TEXT_DARK = colors.HexColor('#1a1a1a')
    TEXT_MUTED = colors.HexColor('#44505c')
    LINE_GREY = colors.HexColor('#c9d3de')
    ROW_ALT = colors.HexColor('#f4f8fc')
    TEAL_BG = colors.HexColor('#e7f5ef')

    def __init__(self, generated_by=None):
        self.generated_by = str(generated_by) if generated_by else 'System'

    def generate_sale_receipt(self, sale):
        """Return a PDF ``BytesIO`` stream for ``sale``."""
        items = list(sale.items.select_related('fish_size').all())
        customer = sale.customer
        customer_name = customer.name if customer else 'Walk-in customer'
        customer_phone = (customer.phone if customer else None) or '-'
        customer_email = (customer.email if customer else None) or '-'
        cashier_name = sale.cashier.name if sale.cashier else '-'
        sale_time = timezone.localtime(sale.timestamp) if timezone.is_aware(sale.timestamp) else sale.timestamp
        sale_date = sale_time.strftime('%b %d, %Y')
        generated_date = sale_time.strftime('%m/%d/%Y')

        buffer = BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            leftMargin=self.margin,
            rightMargin=self.margin,
            topMargin=self.margin,
            bottomMargin=self.margin,
            title=f'Sale Receipt {sale.id}',
            author='Fresh Victoria Fish',
        )

        styles = getSampleStyleSheet()
        usable = self.page_width - (2 * self.margin)

        brand_style = ParagraphStyle(
            'receipt-brand', parent=styles['Normal'], fontName='Helvetica-Bold',
            fontSize=22, leading=26, alignment=1, textColor=self.BRAND_BLUE,
        )
        brand_sub_style = ParagraphStyle(
            'receipt-brand-sub', parent=styles['Normal'], fontName='Helvetica',
            fontSize=11, leading=14, alignment=1, textColor=self.TEXT_DARK,
        )
        contact_style = ParagraphStyle(
            'receipt-contact', parent=styles['Normal'], fontName='Helvetica',
            fontSize=8.5, leading=12, alignment=1, textColor=self.TEXT_MUTED,
        )
        receipt_title_style = ParagraphStyle(
            'receipt-title', parent=styles['Normal'], fontName='Helvetica-Bold',
            fontSize=16, leading=20, alignment=0, textColor=self.BRAND_BLUE,
        )
        badge_style = ParagraphStyle(
            'receipt-badge', parent=styles['Normal'], fontName='Helvetica-Bold',
            fontSize=9, leading=12, alignment=1, textColor=self.TEAL,
            borderColor=self.TEAL, borderWidth=1, borderPadding=4,
        )
        meta_style = ParagraphStyle(
            'receipt-meta', parent=styles['Normal'], fontName='Helvetica',
            fontSize=9, leading=15, textColor=self.TEXT_DARK,
        )
        header_cell_style = ParagraphStyle(
            'receipt-th', parent=styles['Normal'], fontName='Helvetica-Bold',
            fontSize=8.5, leading=11, textColor=colors.white,
        )
        item_style = ParagraphStyle(
            'receipt-item', parent=styles['Normal'], fontName='Helvetica',
            fontSize=9, leading=12, textColor=self.TEXT_DARK,
        )
        total_label_style = ParagraphStyle(
            'receipt-total-label', parent=styles['Normal'], fontName='Helvetica-Bold',
            fontSize=9.5, leading=12, textColor=self.TEXT_DARK,
        )
        total_value_style = ParagraphStyle(
            'receipt-total-value', parent=styles['Normal'], fontName='Helvetica-Bold',
            fontSize=11, leading=13, alignment=2, textColor=self.TEXT_DARK,
        )
        summary_style = ParagraphStyle(
            'receipt-summary', parent=styles['Normal'], fontName='Helvetica',
            fontSize=9, leading=13, textColor=self.TEXT_DARK,
        )
        summary_right_style = ParagraphStyle(
            'receipt-summary-right', parent=summary_style, alignment=2,
        )
        grand_label_style = ParagraphStyle(
            'receipt-grand-label', parent=styles['Normal'], fontName='Helvetica-Bold',
            fontSize=12, leading=15, alignment=2, textColor=self.BRAND_BLUE,
        )
        grand_value_style = ParagraphStyle(
            'receipt-grand-value', parent=styles['Normal'], fontName='Helvetica-Bold',
            fontSize=13, leading=16, alignment=2, textColor=self.BRAND_BLUE,
        )
        footer_bold_style = ParagraphStyle(
            'receipt-footer-bold', parent=styles['Normal'], fontName='Helvetica-Bold',
            fontSize=9.5, leading=13, alignment=1, textColor=self.TEXT_DARK,
        )
        footer_style = ParagraphStyle(
            'receipt-footer', parent=styles['Normal'], fontName='Helvetica',
            fontSize=8, leading=12, alignment=1, textColor=self.TEXT_DARK,
        )

        story = []

        # Top brand banner
        story.append(Table(
            [['']], colWidths=[usable], rowHeights=[6],
            style=[('BACKGROUND', (0, 0), (-1, -1), self.BRAND_BLUE)],
        ))
        story.append(Spacer(1, 10))
        story.append(self._fish_logo())
        story.append(Spacer(1, 2))
        story.append(Paragraph('FRESH VICTORIA FISH', brand_style))
        story.append(Paragraph('Fresh Catch &amp; Seafood Specialists', brand_sub_style))
        story.append(Spacer(1, 3))
        story.append(Paragraph(
            'Moran Trade Center, off namanga road, opposite Nurumist Lighting, next to KennyTon Electronics &bull; Tel: +254706073832 &bull; www.freshvictoriafish.com',
            contact_style,
        ))
        story.append(Spacer(1, 8))
        story.append(HRFlowable(width='100%', thickness=0.8, color=self.LINE_GREY))
        story.append(Spacer(1, 8))

        # Receipt title and paid badge
        if sale.status == 'CANCELED':
            badge_text, badge_color = 'CANCELED', colors.HexColor('#b23b3b')
        elif Decimal(sale.amount_paid_now) >= Decimal(sale.total_amount):
            badge_text, badge_color = 'PAID', self.TEAL
        else:
            badge_text, badge_color = 'PARTIAL', colors.HexColor('#b07a12')
        badge = ParagraphStyle('receipt-badge-live', parent=badge_style,
                               textColor=badge_color, borderColor=badge_color)
        title_table = Table(
            [[Paragraph('DIGITAL SALE RECEIPT', receipt_title_style), Paragraph(badge_text, badge)]],
            colWidths=[usable - 95, 95],
        )
        title_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (1, 0), (1, 0), 'CENTER'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]))
        story.append(title_table)
        story.append(Spacer(1, 8))
        story.append(HRFlowable(width='100%', thickness=0.8, color=self.LINE_GREY))
        story.append(Spacer(1, 10))

        # Customer and sale metadata
        left_meta = (
            f'<b>CUSTOMER:</b> {escape(customer_name)}<br/>'
            f'<b>PHONE:</b> {escape(customer_phone)}<br/>'
            f'<b>EMAIL:</b> {escape(customer_email)}<br/>'
            f'<b>RECEIPT NO:</b> #{escape(str(sale.id))}<br/>'
            f'<b>SALE DATE:</b> {escape(sale_date)}'
        )
        right_meta = (
            f'<b>CASHIER:</b> {escape(cashier_name)}<br/>'
            f'<b>STATUS:</b> {escape(sale.get_status_display() if hasattr(sale, "get_status_display") else str(sale.status).title())}'
        )
        meta_table = Table(
            [[Paragraph(left_meta, meta_style), Paragraph(right_meta, meta_style)]],
            colWidths=[usable / 2, usable / 2],
        )
        meta_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (0, 0), 0),
            ('RIGHTPADDING', (0, 0), (0, 0), 12),
            ('LEFTPADDING', (1, 0), (1, 0), 14),
            ('LINEAFTER', (0, 0), (0, 0), 0.8, self.LINE_GREY),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]))
        story.append(meta_table)
        story.append(Spacer(1, 10))
        story.append(HRFlowable(width='100%', thickness=0.8, color=self.LINE_GREY))
        story.append(Spacer(1, 12))

        # Items table
        rows = [[
            Paragraph('ITEM DESCRIPTION', header_cell_style),
            Paragraph('UNIT PRICE', header_cell_style),
            Paragraph('WEIGHT (kg)', header_cell_style),
            Paragraph('TOTAL AMOUNT', header_cell_style),
        ]]
        total_weight = Decimal('0.00')
        subtotal = Decimal('0.00')
        for item in items:
            weight = Decimal(item.weight)
            rate = Decimal(item.rate_charged)
            line_total = self._item_total(item)
            total_weight += weight
            subtotal += line_total
            size_name = str(item.fish_size.name)
            description = size_name if size_name.lower().startswith('size') else f'Size {size_name}'
            if item.is_fried:
                description = f'{description} (Fried)'
            rows.append([
                Paragraph(escape(description), item_style),
                Paragraph(f'{self._money(rate)} / kg', item_style),
                Paragraph(f'{weight:,.2f} kg', item_style),
                Paragraph(self._money(line_total), item_style),
            ])
        if not items:
            rows.append([
                Paragraph('No items recorded for this sale.', item_style), '', '', '',
            ])
        col_widths = [usable * 0.40, usable * 0.20, usable * 0.17, usable * 0.23]
        items_table = Table(rows, colWidths=col_widths, repeatRows=1)
        item_style_commands = [
            ('BACKGROUND', (0, 0), (-1, 0), self.TABLE_BLUE),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
            ('ALIGN', (1, 0), (1, 0), 'LEFT'),
            ('FONTNAME', (0, 0), (-1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, self.LINE_GREY),
            ('TOPPADDING', (0, 0), (-1, -1), 7),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
            ('LEFTPADDING', (0, 0), (-1, -1), 8),
            ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ]
        for row_index in range(1, len(rows)):
            if row_index % 2 == 0:
                item_style_commands.append(('BACKGROUND', (0, row_index), (-1, row_index), self.ROW_ALT))
        items_table.setStyle(TableStyle(item_style_commands))
        story.append(items_table)
        story.append(Spacer(1, 10))

        # Combined totals strip
        grand_total = Decimal(sale.total_amount)
        totals_table = Table(
            [[
                Paragraph('TOTAL WEIGHT:', total_label_style),
                Paragraph(f'{total_weight:,.2f} kg', total_value_style),
                Paragraph('TOTAL AMOUNT:', total_label_style),
                Paragraph(self._money(grand_total), total_value_style),
            ]],
            colWidths=[usable * 0.24, usable * 0.26, usable * 0.26, usable * 0.24],
        )
        totals_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), self.TEAL_BG),
            ('BOX', (0, 0), (-1, -1), 1, self.TEAL),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, self.LINE_GREY),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        story.append(totals_table)
        story.append(Spacer(1, 10))

        # Subtotal, tax, and grand total
        summary_table = Table(
            [
                [Paragraph('Subtotal:', summary_style), Paragraph(self._money(subtotal), summary_right_style)],
                [Paragraph('VAT / Sales Tax (0% - Seafood Exempt):', summary_style), Paragraph(self._money(Decimal('0.00')), summary_right_style)],
                [Paragraph('GRAND TOTAL:', grand_label_style), Paragraph(self._money(grand_total), grand_value_style)],
            ],
            colWidths=[usable * 0.48, usable * 0.22],
            hAlign='RIGHT',
        )
        summary_table.setStyle(TableStyle([
            ('ALIGN', (0, 0), (0, 0), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LINEABOVE', (0, 2), (-1, 2), 0.8, self.LINE_GREY),
            ('LINEBELOW', (1, 2), (1, 2), 1.2, self.TEAL),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ]))
        story.append(summary_table)
        story.append(Spacer(1, 10))

        # Footer
        story.append(HRFlowable(width='100%', thickness=0.6, color=self.LINE_GREY, dash=[3, 3]))
        story.append(Spacer(1, 8))
        story.append(Paragraph('Thank you for shopping at Fresh Victoria Fish!', footer_bold_style))
        story.append(Paragraph('Your fresh seafood was sustainably caught and handled with care.', footer_style))
        story.append(Spacer(1, 4))
        story.append(Paragraph(
            '<b>Return Policy:</b> Fish sold cannot be returned to the shop',
            footer_style,
        ))
        story.append(Paragraph(
            f'Receipt generated digitally on {escape(generated_date)} &bull; Cashier: {escape(cashier_name)}',
            footer_style,
        ))

        doc.build(story)
        buffer.seek(0)
        return buffer

    def _money(self, value):
        return f'{self.currency} {Decimal(value):,.2f}'

    @staticmethod
    def _item_total(item):
        return (Decimal(item.weight) * Decimal(item.rate_charged)) + Decimal(item.frying_fee_applied or 0)

    def _fish_logo(self):
        """Draw a small vector fish so the receipt needs no external image file."""
        logo = Drawing(210, 54)
        teal = colors.HexColor('#2f8f8f')
        dark = colors.HexColor('#1f5f6b')
        light = colors.HexColor('#9fd8cf')
        logo.add(Polygon([64, 27, 20, 47, 32, 27, 20, 7], fillColor=teal, strokeColor=dark, strokeWidth=1))
        logo.add(Ellipse(106, 27, 46, 17, fillColor=teal, strokeColor=dark, strokeWidth=1))
        logo.add(Ellipse(114, 22, 28, 7, fillColor=light, strokeColor=light))
        logo.add(Polygon([80, 43, 100, 53, 118, 43], fillColor=teal, strokeColor=dark, strokeWidth=1))
        logo.add(Polygon([96, 11, 110, 4, 116, 14], fillColor=teal, strokeColor=dark, strokeWidth=1))
        logo.add(Circle(134, 31, 4, fillColor=colors.white, strokeColor=dark, strokeWidth=1))
        logo.add(Circle(134, 31, 1.6, fillColor=dark, strokeColor=None))
        logo.add(Line(149, 24, 141, 21, strokeColor=dark, strokeWidth=1.2))
        logo.hAlign = 'CENTER'
        return logo
