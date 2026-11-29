"""Klient for JSON-API-et på ringqso.no (bare lesing).

Klienten følger reglene i API-et:

* Hvert GET-svar har en ETag. Klienten husker den per adresse og sender den
  tilbake i If-None-Match. Får vi 304, brukes forrige svar.
* API-et spørres aldri oftere enn én gang i minuttet, uansett adresse.
  Spør man samme adresse oftere, får man forrige svar fra minnet. Spør man en
  ny adresse for tidlig, venter klienten til minuttet er gått.
* Lesing krever ingen nøkkel, så klienten sender aldri Authorization.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Optional

DEFAULT_BASE_URL = "https://ringqso.no/api/v1.php"
MIN_INTERVAL_S = 60.0  # minste tid mellom to forespørsler mot API-et, uansett adresse
USER_AGENT = "RingSDR-agent/0.1 (+https://github.com/paalajohansen/ringsdr)"


class RingQSOError(Exception):
    """Feil fra API-et, med HTTP-status og den norske meldingen fra siden."""

    def __init__(self, status: int, error: str, message: str):
        super().__init__(message or error or f"HTTP {status}")
        self.status = status
        self.error = error
        self.message = message


@dataclass
class _CacheEntry:
    etag: Optional[str]
    data: Any
    fetched_at: float  # monotonic tid for siste forespørsel mot adressen


class RingQSOClient:
    """Leser ringer fra ringqso.no med ETag og minst 60 s mellom forespørsler.

    ``use_path_param=True`` bruker ``v1.php?path=...`` i stedet for
    ``v1.php/...``, for miljøer som ikke kan sende stier etter filnavnet.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        min_interval: float = MIN_INTERVAL_S,
        timeout: float = 10.0,
        use_path_param: bool = False,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        opener: Optional[urllib.request.OpenerDirector] = None,
    ):
        if min_interval < MIN_INTERVAL_S:
            raise ValueError("API-et skal ikke spørres oftere enn én gang i minuttet")
        self.base_url = base_url.rstrip("/")
        self.min_interval = min_interval
        self.timeout = timeout
        self.use_path_param = use_path_param
        self._clock = clock
        self._sleep = sleep
        self._last_request: Optional[float] = None  # monotonic tid for siste forespørsel, uansett adresse
        self._opener = opener or urllib.request.build_opener()
        self._cache: dict[str, _CacheEntry] = {}
        self._lock = threading.Lock()
        self.requests_sent = 0  # nyttig i tester og statuslogg

    # --- Endepunkter ---------------------------------------------------

    def today(self) -> list[dict]:
        """GET /today: dagens ringer (norsk dato), sortert på klokkeslett."""
        return _as_list(self.get("today"), "sessions", "rings", "today")

    def active(self) -> list[dict]:
        """GET /active: ringene som pågår nå, med deltakerliste."""
        return _as_list(self.get("active"), "sessions", "rings", "active")

    def ring_session(self, ring_id: int, date: str = "today") -> dict:
        """GET /rings/{id}/{dato}. Datoen kan være YYYY-MM-DD, today eller next."""
        return self.get(f"rings/{int(ring_id)}/{urllib.parse.quote(date)}")

    # --- Felles GET ----------------------------------------------------

    def url_for(self, path: str, params: Optional[dict] = None) -> str:
        path = path.strip("/")
        query = dict(params or {})
        if self.use_path_param:
            query = {"path": path, **query}
            url = self.base_url
        else:
            url = f"{self.base_url}/{path}" if path else self.base_url + "/"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        return url

    def get(self, path: str, params: Optional[dict] = None) -> Any:
        url = self.url_for(path, params)
        with self._lock:
            entry = self._cache.get(url)
            now = self._clock()
            if entry and now - entry.fetched_at < self.min_interval:
                return entry.data
            if self._last_request is not None and now - self._last_request < self.min_interval:
                if entry:
                    return entry.data  # forrige svar er godt nok til neste runde
                self._sleep(self.min_interval - (now - self._last_request))
                now = self._clock()
            self._last_request = now

            req = urllib.request.Request(url, method="GET")
            req.add_header("Accept", "application/json")
            req.add_header("User-Agent", USER_AGENT)
            if entry and entry.etag:
                req.add_header("If-None-Match", entry.etag)

            self.requests_sent += 1
            try:
                with self._opener.open(req, timeout=self.timeout) as resp:
                    body = resp.read()
                    etag = resp.headers.get("ETag")
                    status = resp.status
            except urllib.error.HTTPError as e:
                if e.code == 304 and entry:
                    entry.fetched_at = now
                    new_etag = e.headers.get("ETag") if e.headers else None
                    if new_etag:
                        entry.etag = new_etag
                    return entry.data
                raise _error_from(e.code, e.read()) from None

            if status == 304 and entry:  # noen openere gir 304 uten unntak
                entry.fetched_at = now
                return entry.data

            data = json.loads(body.decode("utf-8")) if body else None
            self._cache[url] = _CacheEntry(etag=etag, data=data, fetched_at=now)
            return data


def _error_from(status: int, body: bytes) -> RingQSOError:
    error, message = "", ""
    try:
        payload = json.loads(body.decode("utf-8"))
        error = str(payload.get("error", ""))
        message = str(payload.get("message", ""))
    except (ValueError, AttributeError, UnicodeDecodeError):
        pass
    return RingQSOError(status, error, message)


def _as_list(data: Any, *keys: str) -> list[dict]:
    """Godta både en ren liste og et objekt som pakker lista inn."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in keys:
            value = data.get(key)
            if isinstance(value, list):
                return value
    return []
