import uuid
from datetime import datetime, timezone

from google.cloud import pubsub_v1

TOPIC = "projects/acme-data-prod/topics/orders-events"
_publisher = pubsub_v1.PublisherClient()


def build_order_created(order):
    return {
        "event_id": str(uuid.uuid4()),
        "event_ts": order.created_at.isoformat(),
        "order_id": order.id,
        "cust_id": order.customer_id,
        "amount": str(order.total),
        "currency": order.currency,
    }


def publish_order_created(order):
    import json
    payload = json.dumps(build_order_created(order)).encode("utf-8")
    future = _publisher.publish(TOPIC, payload, event_type="OrderCreated", version="2")
    return future.result(timeout=30)
