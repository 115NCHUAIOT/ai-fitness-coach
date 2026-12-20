"""Shared access to the public Open-Meteo service and bounded retry cooldown."""

import logging
from threading import Lock
from time import monotonic

import httpx

logger = logging.getLogger(__name__)
_lock = Lock()
_retry_after = 0.0


def get_open_meteo(url, *, params, timeout):
    global _retry_after
    with _lock:
        if monotonic() < _retry_after:
            raise ValueError("Open-Meteo waiting to retry")
        try:
            response = httpx.get(url, params=params, timeout=timeout)
            response.raise_for_status()
            return response
        except httpx.HTTPError as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            if status in (403, 429) or status is None or status >= 500:
                _retry_after = monotonic() + 60
            # Operational diagnostics exclude the URL, coordinates or any credentials.
            logger.warning("Open-Meteo request failed (%s, HTTP %s)", type(exc).__name__, status)
            raise
