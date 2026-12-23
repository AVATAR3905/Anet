from envelope.envelope import Envelope

def handle(msg, cache, sink):
    env = Envelope(msg.headers["source"], msg.value, msg.value["event_ts"])
    key = env.dedup_key()
    if key in cache:
        log.debug("duplicate suppressed scan_id=%s dedup_key=%s", msg.value["scan_id"], key)
        return
    cache.add(key)
    sink.insert(dedup_key=key, **msg.value)
