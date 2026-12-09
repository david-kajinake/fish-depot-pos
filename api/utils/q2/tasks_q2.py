import django_q

from django.core.mail import EmailMessage

from api.models import Customer, Supplier, Sale, SaleItem, Day, FishSize, Spoilage, StockReconciliation, SystemSetting
from django.utils import timezone
from decimal import Decimal
from api.utils.generate_statement import StatementGenerator
from api.utils.updates import Update


def _send_statement(email, subject, filename, pdf_stream):
    message = EmailMessage(subject=subject, body='Please find the requested statement attached.', to=[email])
    message.attach(filename, pdf_stream.read(), 'application/pdf')
    message.send(fail_silently=False)
    return f'Statement successfully emailed to {email}'


def notify_multiple_invalid_login_attempts(contact_to_notify, client_ip, attempts):
    """Send a batched suspicious-login alert containing all 3 failed attempts."""
    return Update().notify_multiple_invalid_login_attempts(contact_to_notify, client_ip, attempts)