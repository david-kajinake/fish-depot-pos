from django.db import migrations


def backfill_legacy_receipts(apps, schema_editor):
    """Preserve pre-physical-receipt history without rewriting stock balances.

    Older deliveries have no measured receipt. Treat their claimed weight as the
    accepted weight, because any historic loss cannot be allocated reliably by
    size. New deliveries record the real measured variance per size.
    """
    FishStock = apps.get_model('api', 'FishStock')
    ReceivedStock = apps.get_model('api', 'ReceivedStock')

    for claim in FishStock.objects.select_related('invoice').iterator():
        if ReceivedStock.objects.filter(invoice_id=claim.invoice_id, fish_size_id=claim.fish_size_id).exists():
            continue
        ReceivedStock.objects.create(
            invoice_id=claim.invoice_id,
            fish_size_id=claim.fish_size_id,
            weight_received=claim.weight_received,
            unit_cost=claim.unit_buying_price,
            total_cost=claim.total_cost,
            claimed_weight=claim.weight_received,
            weight_loss=0,
            recorded_by_id=claim.invoice.recorded_by_id,
        )


class Migration(migrations.Migration):
    dependencies = [('api', '0022_received_stock_weight_loss')]

    operations = [migrations.RunPython(backfill_legacy_receipts, migrations.RunPython.noop)]
