"""Last opp WSPR-spotter fra mottakeren til wsprnet.org.

Dekodingen gjøres av ka9q-radio: radiod har faste WSPR-kanaler på alle
båndene (seksjonen ``[WSPR]`` i ``config/radiod@ringsdr-hf.conf``), og
``wspr-decoded`` (``jt-decoded -w``) tar opp hver 2-minutters periode og kjører
``wsprd`` på den. ``wsprd`` legger hver dekoding til i ``ALL_WSPR.TXT`` i en
mappe per kanal: ``/var/lib/ka9q-radio/wspr/<ssrc>/ALL_WSPR.TXT``.

Denne modulen leser nye linjer i de filene, retter frekvensen og laster dem
opp til wsprnet.org i én forespørsel, slik wsprdaemon gjør
(``meptspots.php``). Lesingen huskes i en tilstandsfil, så ingenting lastes
opp to ganger etter en omstart, og ingenting går tapt om wsprnet er nede.

Frekvensen: radiod gir kanalen SSRC lik frekvensen i hele kHz, og
``jt-decoded`` gir ``wsprd`` SSRC/1000 som frekvens i MHz. For 20 m blir det
14,096 MHz i stedet for 14,0956 MHz, og alle spottene havner 400 Hz for høyt.
Vi kjenner den riktige frekvensen for hver kanal og retter det her.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable, Optional

log = logging.getLogger("ringsdr.wspr")

DEFAULT_DIR = Path("/var/lib/ka9q-radio/wspr")
DEFAULT_STATE = Path("/var/lib/ringsdr/wspr-state.json")
WSPRNET_URL = "http://wsprnet.org/meptspots.php"
VERSION = "RingSDR-0.1"

# WSPR-frekvensene (dial, USB) innenfor 1–30 MHz. Den samme lista står i
# [WSPR] i config/radiod@ringsdr-hf.conf. Signalene ligger 1400–1600 Hz over.
WSPR_DIAL_HZ = (
    1_836_600,   # 160 m
    3_568_600,   # 80 m
    5_287_200,   # 60 m (Europa)
    5_364_700,   # 60 m (USA, men hørbar her)
    7_038_600,   # 40 m
    10_138_700,  # 30 m
    14_095_600,  # 20 m
    18_104_600,  # 17 m
    21_094_600,  # 15 m
    24_924_600,  # 12 m
    28_124_600,  # 10 m
)


def ssrc_for(dial_hz: int) -> int:
    """SSRC radiod gir en kanal fra konfigfila: frekvensen i hele kHz."""
    return int(round(dial_hz / 1000.0))


DIAL_BY_SSRC = {ssrc_for(f): f for f in WSPR_DIAL_HZ}

_GRID4 = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$", re.I)
_CALL = re.compile(r"^[A-Z0-9/]{3,}$", re.I)


@dataclass(frozen=True)
class Spot:
    date: str  # YYMMDD (UTC)
    time: str  # HHMM (UTC), starten på 2-minutters perioden
    snr: int  # dB i 2500 Hz
    dt: float  # s
    freq_mhz: float  # senderens frekvens, rettet
    message: str  # «LA1ABC JO59 37», «LA1ABC/P 37» eller «<LA1ABC> JO59ab 37»
    drift: int  # Hz/min
    sync: float  # 0–1
    cycles: int
    jitter: int

    def mept_line(self) -> str:
        """Samme format som wsprd skriver i wspr_spots.txt, og som wsprnet tar imot."""
        return (f"{self.date:>6} {self.time:>4} {int(10 * self.sync):3d} {self.snr:3d} "
                f"{self.dt:4.1f} {self.freq_mhz:10.6f}  {self.message:<22} "
                f"{self.drift:2d} {self.cycles:5d} {self.jitter:4d}")


def parse_all_wspr(line: str, ssrc: Optional[int] = None) -> Optional[Spot]:
    """Les én linje fra ALL_WSPR.TXT. Gir None for linjer vi ikke forstår.

    Formatet fra wsprd (WSJT-X 2.x)::

        251216 1830 -21  0.31  14.0975123  LA1ABC JO59 37   0  0.52  1  0   0  0  22   123   456
        dato   tid  snr  dt    frekvens    melding (1–3 ord)  drift sync ipass blocksize jitter
                                                              decodetype nhardmin cycles metric
    """
    tok = line.split()
    if len(tok) < 5 + 1 + 9:
        return None
    date, hhmm, snr, dt, freq = tok[:5]
    tail = tok[-9:]
    words = tok[5:-9]
    if not (re.fullmatch(r"\d{6}", date) and re.fullmatch(r"\d{4}", hhmm)):
        return None
    if not 1 <= len(words) <= 3 or not _CALL.match(words[0].strip("<>")):
        return None
    try:
        f = float(freq)
        spot = Spot(
            date=date, time=hhmm, snr=int(round(float(snr))), dt=float(dt), freq_mhz=f,
            message=" ".join(words), drift=int(tail[0]), sync=float(tail[1]),
            jitter=int(tail[4]), cycles=int(tail[7]),
        )
    except ValueError:
        return None
    if len(words) >= 2 and not (_GRID4.match(words[1]) or words[1].isdigit()):
        return None
    if ssrc is not None and ssrc in DIAL_BY_SSRC:
        # wsprd fikk SSRC/1000 MHz som frekvens. Bytt den ut med den riktige.
        fixed = f - ssrc / 1000.0 + DIAL_BY_SSRC[ssrc] / 1e6
        spot = replace(spot, freq_mhz=round(fixed, 7))
    return spot


# --- Lesing av filene ---------------------------------------------------

@dataclass
class FileState:
    inode: int
    offset: int


class SpotReader:
    """Leser nye, hele linjer fra ALL_WSPR.TXT i hver kanalmappe.

    Posisjonen i hver fil flyttes bare fram med :meth:`commit`, etter at
    wsprnet har tatt imot spottene. Finnes ingen tilstandsfil, begynner vi på
    slutten av filene, så gamle spotter ikke lastes opp på nytt.
    """

    def __init__(self, directory: Path = DEFAULT_DIR, state_file: Optional[Path] = DEFAULT_STATE,
                 *, from_start: bool = False):
        self.directory = directory
        self.state_file = state_file
        self.files: dict[str, FileState] = {}
        self._pending: dict[str, FileState] = {}
        loaded = self._load()
        self._fresh = not loaded and not from_start

    def _load(self) -> bool:
        if self.state_file is None or not self.state_file.exists():
            return False
        try:
            raw = json.loads(self.state_file.read_text())
            self.files = {k: FileState(int(v["inode"]), int(v["offset"])) for k, v in raw.items()}
            return True
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("klarte ikke å lese %s, begynner på slutten av filene: %s", self.state_file, e)
            return False

    def _save(self) -> None:
        if self.state_file is None:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: v.__dict__ for k, v in self.files.items()}, indent=1))
        os.replace(tmp, self.state_file)

    def _paths(self) -> Iterable[tuple[Path, Optional[int]]]:
        try:
            dirs = sorted(p for p in self.directory.iterdir() if p.is_dir())
        except OSError:
            return []
        out = []
        for d in dirs:
            f = d / "ALL_WSPR.TXT"
            if f.is_file():
                out.append((f, int(d.name) if d.name.isdigit() else None))
        return out

    def read_new(self) -> list[Spot]:
        """Nye spotter siden siste commit. Kall commit() når de er levert."""
        spots: list[Spot] = []
        self._pending = {}
        for path, ssrc in self._paths():
            key = str(path)
            try:
                st = path.stat()
            except OSError:
                continue
            prev = self.files.get(key)
            if prev is None:
                start = st.st_size if self._fresh else 0
            elif prev.inode != st.st_ino or st.st_size < prev.offset:
                start = 0  # fila er rotert eller tømt
            else:
                start = prev.offset
            if self._fresh and prev is None:
                self._pending[key] = FileState(st.st_ino, start)
                continue
            if st.st_size == start:
                self._pending[key] = FileState(st.st_ino, start)
                continue
            with path.open("rb") as fh:
                fh.seek(start)
                data = fh.read()
            end = data.rfind(b"\n") + 1  # bare hele linjer, wsprd kan skrive nå
            for raw in data[:end].decode("utf-8", "replace").splitlines():
                spot = parse_all_wspr(raw, ssrc)
                if spot is not None:
                    spots.append(spot)
                elif raw.strip():
                    log.debug("hopper over linje i %s: %r", path, raw)
            self._pending[key] = FileState(st.st_ino, start + end)
        if self._fresh:
            self._fresh = False
            self.files.update(self._pending)
            self._save()
            self._pending = {}
        return spots

    def commit(self) -> None:
        if self._pending:
            self.files.update(self._pending)
            self._pending = {}
            self._save()


# --- Opplasting ---------------------------------------------------------

class WsprnetError(Exception):
    pass


Poster = Callable[[str, bytes, str, float], str]


def http_post(url: str, body: bytes, content_type: str, timeout: float) -> str:
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": content_type, "User-Agent": f"{VERSION} (+https://github.com/paalajohansen/ringsdr)",
    })
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read().decode("utf-8", "replace")


def multipart(fields: dict[str, str], file_field: str, filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = "ringsdr-" + uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        f"Content-Type: text/plain\r\n\r\n".encode() + content + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


_ADDED = re.compile(r"(\d+)\s+out\s+of\s+(\d+)\s+spot", re.I)


@dataclass
class WsprnetUploader:
    call: str
    grid: str
    url: str = WSPRNET_URL
    timeout: float = 60.0
    post: Poster = http_post

    def __post_init__(self):
        self.call = self.call.strip().upper()
        self.grid = self.grid.strip()[:6]  # wsprnet avviser lokatorer med mer enn 6 tegn
        if not _CALL.match(self.call):
            raise ValueError(f"ugyldig kallesignal: {self.call!r}")
        if not _GRID4.match(self.grid):
            raise ValueError(f"ugyldig lokator: {self.grid!r} (4 eller 6 tegn, f.eks. AB12cd)")

    def upload(self, spots: list[Spot]) -> tuple[int, int]:
        """Last opp spottene. Gir (lagt til, lest) fra svaret til wsprnet.

        Duplikater avvises av wsprnet, så det er trygt å sende på nytt.
        """
        lines = sorted(s.mept_line() for s in spots)
        body, ctype = multipart(
            {"version": VERSION, "call": self.call, "grid": self.grid},
            "allmept", "wspr_spots.txt", ("\n".join(lines) + "\n").encode(),
        )
        try:
            text = self.post(self.url, body, ctype, self.timeout)
        except (urllib.error.URLError, OSError) as e:
            raise WsprnetError(f"fikk ikke kontakt med wsprnet: {e}") from e
        m = _ADDED.search(text)
        if not m:
            raise WsprnetError(f"skjønner ikke svaret fra wsprnet: {text.strip()[-300:]!r}")
        return int(m.group(1)), int(m.group(2))


# --- Løkka --------------------------------------------------------------

@dataclass
class WsprService:
    reader: SpotReader
    uploader: Optional[WsprnetUploader]  # None: bare vis spottene (--dry-run)
    retry_after: float = 120.0  # s etter en feil
    max_retry: float = 900.0
    monotonic: Callable[[], float] = time.monotonic
    _next_try: float = 0.0
    _backoff: float = 0.0

    def step(self) -> int:
        """Én runde. Gir antall spotter som ble levert."""
        now = self.monotonic()
        if now < self._next_try:
            return 0
        spots = self.reader.read_new()
        if not spots:
            self.reader.commit()
            return 0
        if self.uploader is None:
            for s in spots:
                print(s.mept_line(), flush=True)
            self.reader.commit()
            return len(spots)
        try:
            added, read = self.uploader.upload(spots)
        except WsprnetError as e:
            # Etter en tidsavbrudd kan wsprnet fortsatt lagre spottene. Vent litt
            # før vi prøver igjen. Det som alt er lagret, avvises da som duplikater.
            self._backoff = min(self.max_retry, (self._backoff * 2) or self.retry_after)
            self._next_try = now + self._backoff
            log.warning("%s. Prøver %d spotter igjen om %.0f s", e, len(spots), self._backoff)
            return 0
        self._backoff = 0.0
        if read < len(spots):
            # wsprnet sluttet å lese underveis («Upload limit reached»). Prøv alt
            # igjen litt senere. Det som ble lest, avvises som duplikater.
            self._next_try = now + self.retry_after
            log.warning("wsprnet leste bare %d av %d spotter, prøver resten igjen om %.0f s",
                        read, len(spots), self.retry_after)
            return added
        self.reader.commit()
        log.info("lastet opp %d spotter til wsprnet (%d nye, resten duplikater)", len(spots), added)
        return added
