import dateparse


def parse_row(row):
    return {
        'supplier_id': row['supplier_id'],
        'invoice_no': row['invoice_no'],
        'invoice_date': dateparse.parse(row['invoice_date']).date(),
        'due_date': dateparse.parse(row['due_date']).date(),
        'amount': round(float(row['amount']), 2),
        'currency': row.get('currency') or 'EUR',
    }
