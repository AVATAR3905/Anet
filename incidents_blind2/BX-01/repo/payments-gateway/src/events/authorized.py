def to_record(auth):
    return {
        "auth_id": auth.id,
        "merchant_id": auth.merchant_id,
        "event_time": int(auth.created_at.timestamp() * 1_000_000),
        "amount_minor": auth.amount_minor,
        "currency": auth.currency,
    }
