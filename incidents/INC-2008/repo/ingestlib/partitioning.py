"""Partition helpers shared by all ingestion jobs (ingestlib 2.14.0)."""
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


def partition_date(epoch_seconds: float) -> str:
    """Return the YYYYMMDD partition suffix for an event timestamp."""
    ts = datetime.fromtimestamp(epoch_seconds)
    return ts.strftime("%Y%m%d")


def partition_decorator(table: str, epoch_seconds: float) -> str:
    return f"{table}${partition_date(epoch_seconds)}"
