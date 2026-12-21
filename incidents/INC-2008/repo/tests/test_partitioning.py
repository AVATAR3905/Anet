from ingestlib.partitioning import partition_date

def test_partition_date_midday():
    assert partition_date(1765972800) == "20251217"   # 2025-12-17T12:00:00Z (CI runs with TZ=UTC)
