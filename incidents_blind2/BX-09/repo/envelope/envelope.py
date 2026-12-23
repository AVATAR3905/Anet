import hashlib
import json
from datetime import datetime, timezone


class Envelope:
    def __init__(self, source, payload, event_ts):
        self.source = source
        self.payload = payload
        self.event_ts = event_ts
        # audit: when this process received the message
        self.ingested_at = datetime.now(timezone.utc).isoformat()

    def dedup_key(self) -> str:
        # stable hash of the envelope contents
        return hashlib.sha1(json.dumps(self.__dict__, sort_keys=True, default=str).encode()).hexdigest()[:16]
