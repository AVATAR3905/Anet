import math
from datetime import datetime, timedelta, timezone

def extract(client, cfg, obj):
    since = datetime.now(timezone.utc) - timedelta(hours=cfg["lookback_hours"])
    page, rows = 1, []
    while True:
        # every page is one API call against the org-wide daily allocation
        resp = client.get("/services/v58/query", params={"q": f"{obj}_changes", "since": since.isoformat(),
                                                           "page": page, "page_size": cfg["page_size"]},
                          retries=cfg["max_retries"])
        rows += resp["records"]
        if not resp["has_more"]:
            return rows
        page += 1
