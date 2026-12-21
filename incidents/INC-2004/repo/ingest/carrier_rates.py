import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
import yaml

log = logging.getLogger("carrier_rates_ingest")

# CarrierHub contract: 600 requests/min per API key; excess calls get HTTP 429 with a Retry-After header.


def _session():
    s = requests.Session()
    s.headers["User-Agent"] = "acme-data-ingest/1.4"
    return s


def fetch_lane(session, cfg, lane):
    url = f"{cfg['api_base_url']}?origin={lane['origin']}&dest={lane['dest']}&weight_class={lane['weight_class']}"
    for attempt in range(1, cfg["max_retries"] + 1):
        resp = session.get(url, timeout=cfg["request_timeout_seconds"])
        if resp.status_code == 429:
            backoff = 2 ** (attempt - 1)  # 1s, 2s, 4s
            log.warning("HTTP 429 Too Many Requests lane=%s retry_after=%s attempt=%d/%d backoff=%ds",
                        lane["id"], resp.headers.get("Retry-After"), attempt, cfg["max_retries"], backoff)
            time.sleep(backoff)
            continue
        resp.raise_for_status()
        return resp.json()
    log.error("Lane skipped after %d attempts lane=%s", cfg["max_retries"], lane["id"])
    return None


def run(lanes):
    cfg = yaml.safe_load(open("config/carrier_rates_ingest.yaml"))
    session = _session()
    ok, failed = [], 0
    with ThreadPoolExecutor(max_workers=cfg["concurrency"]) as pool:
        futures = [pool.submit(fetch_lane, session, cfg, lane) for lane in lanes]
        for f in as_completed(futures):
            r = f.result()
            if r is None:
                failed += 1
            else:
                ok.append(r)
    ratio = len(ok) / max(1, len(lanes))
    if ratio < cfg["min_success_ratio"]:
        raise RuntimeError(f"only {ratio:.0%} lanes fetched")
    log.info("Run complete: lanes_ok=%d lanes_failed=%d ratio=%.2f", len(ok), failed, ratio)
    return ok
