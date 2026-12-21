import json
import logging

from google.api_core import retry
from google.cloud import pubsub_v1

TOPIC = "projects/acme-data-prod/topics/clickstream-events"
_publisher = pubsub_v1.PublisherClient(
    publisher_options=pubsub_v1.types.PublisherOptions(enable_message_ordering=False),
)
_RETRY = retry.Retry(initial=0.1, maximum=8.0, multiplier=2.0, deadline=60.0)
log = logging.getLogger("publisher")


def publish(event, buffer):
    data = json.dumps(event).encode("utf-8")
    try:
        return _publisher.publish(TOPIC, data, retry=_RETRY).result(timeout=60)
    except Exception as exc:
        log.warning("publish failed (%s); buffering locally", exc)
        buffer.append(data)  # bounded local buffer, 100k events
