import asyncio
from tenacity import retry, stop_after_attempt, wait_exponential

@retry(stop=stop_after_attempt(5), wait=wait_exponential(min=2, max=32))
async def fetch_symbol(session, sym):
    r = await session.get(f"{BASE}/latest", params={"base": "USD", "symbols": sym})
    r.raise_for_status()
    log.info("fetched", extra={"symbol": sym})
    return r.json()
