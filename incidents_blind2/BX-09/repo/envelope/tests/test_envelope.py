from envelope.envelope import Envelope

def test_dedup_key_is_stable():
    e = Envelope("parcelnet", {"scan_id": "SCN-1"}, "2026-12-01T00:00:00Z")
    assert e.dedup_key() == e.dedup_key()
