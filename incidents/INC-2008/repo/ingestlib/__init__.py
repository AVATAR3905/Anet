import logging, time
__version__ = "2.14.0"
logging.getLogger(__name__).info("ingestlib %s initialised; local tz offset=%s", __version__, time.strftime("%z"))
