from money.formatter import MoneyFormatter


def to_event(txn):
    return {
        "event_id": txn.event_id,
        "payment_id": txn.payment_id,
        "merchant_id": txn.merchant_id,
        "amount_minor": MoneyFormatter.display(txn.amount_minor, txn.currency),
        "currency": txn.currency,
        "status": txn.status,
        "event_ts": txn.captured_at.isoformat(),
    }
