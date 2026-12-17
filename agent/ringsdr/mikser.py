"""Mikseren: lager én strøm per ring av alle mottakerne som hører den.

Kjører i Docker på NAS-en ved siden av Icecast (synology/docker-compose.yml).
Hver mottaker sender ``<kHz>-<kallesignal>.mp3``, for eksempel
``3686-lb7pj.mp3``, med tidskode og SNR inne i MP3-rammene
(``ringsdr.tidsstempel`` og ``ringsdr.tidskode``). Mikseren

1. ser i ``status-json.xsl`` hvert 2. sekund hvilke slike strømmer som går,
   og grupperer dem etter frekvens. Ingenting må settes opp for en ny mottaker.
2. lytter på hver av dem, dekoder lyden og legger den på en felles tidslinje
   etter tidskoden.
3. spiller av tidslinjen ``MIKSER_FORSINKELSE`` sekunder bak klokka (standard 1,5 s),
   velger mottakeren med best SNR, og X-fader over når en annen er klart
   bedre (3 dB i 1 s).
4. sender resultatet til ``<kHz>.mp3``, som lytterne og ringqso.no bruker.
   StreamTitle viser hvilken mottaker som er valgt.
5. skriver ``ringsdr-status.json`` hvert 2. sekund, som Icecast viser på
   https://sdr.ringqso.no/status/ringsdr-status.json (statusside på ringqso.no).

Med bare én mottaker går lyden rett gjennom, bare litt forsinket.
Se docs/mikser.md.

    python3 -m ringsdr.mikser            # http://icecast:8000, passord fra icecast.xml
"""

from __future__ import annotations

import base64
import json
import logging
import math
import os
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from array import array
from collections import deque
from dataclasses import dataclass
from typing import Optional

from . import tidskode

log = logging.getLogger("ringsdr.mikser")

RATE = 24000  # mikseren arbeider i 24 kHz mono, samme som MP3-en ut
BLOCK = 480  # 20 ms
BUFFER_S = 8.0  # så mye lyd tas vare på per mottaker
RESYNC = RATE * 3 // 1000  # flytt lesepunktet bare når det er mer enn 3 ms feil
EPOCH_EVENTS = 20  # median over de siste 20 blokkene med tidskode (30 s)

# Fra Icecast til øret: nett, Icecast og RingSDR-spilleren (målt rundt 0,7 s).
LISTENER_EXTRA_S = 0.7
STATUS_EVERY_S = 2.0
PLAIN_RE = re.compile(r"^(\d+(?:\.\d+)?)\.mp3$")
INPUT_RE = re.compile(r"^(\d+(?:\.\d+)?)-([a-z0-9_]+)\.mp3$")


def call_from_tag(tag: str) -> str:
    return tag.upper().replace("_", "/")


def group_inputs(mounts) -> dict[str, list[str]]:
    """{'3686': ['3686-la1abc.mp3', '3686-lb7pj.mp3']} fra navnene i Icecast."""
    out: dict[str, list[str]] = {}
    for m in mounts:
        hit = INPUT_RE.match(m)
        if hit:
            out.setdefault(hit.group(1), []).append(m)
    return {k: sorted(v) for k, v in out.items()}


# --------------------------------------------------------------------------
# Valg av mottaker


@dataclass
class Selector:
    """Velger mottaker etter SNR, med hysterese og X-fade.

    ``step`` tar SNR for mottakerne som har lyd nå (None = ukjent), og gir
    tilbake hvem som skal spilles i denne blokka, med forsterkning ved start
    og slutt av blokka.
    """

    hyst_db: float = 3.0
    hold_blocks: int = 50  # 1 s
    fade_blocks: int = 15  # 0,3 s
    current: Optional[str] = None
    fade_from: Optional[str] = None
    fade_pos: int = 0
    challenger: Optional[str] = None
    challenge: int = 0

    def step(self, snrs: dict[str, Optional[float]]) -> list[tuple[str, float, float]]:
        if not snrs:
            self.current = self.fade_from = self.challenger = None
            return []

        def val(name):
            v = snrs.get(name)
            return -99.0 if v is None else v

        if self.current not in snrs:
            # Mottakeren forsvant (eller ingen var valgt): ta den beste, med en
            # kort inntoning så det ikke klikker.
            self.current = max(sorted(snrs), key=val)
            self.fade_from = self.challenger = None
            return [(self.current, 0.0, 1.0)]

        if self.fade_from is not None:
            p0 = self.fade_pos / self.fade_blocks
            p1 = (self.fade_pos + 1) / self.fade_blocks
            self.fade_pos += 1
            out = [(self.current, math.sin(p0 * math.pi / 2), math.sin(p1 * math.pi / 2))]
            if self.fade_from in snrs:
                out.append((self.fade_from, math.cos(p0 * math.pi / 2), math.cos(p1 * math.pi / 2)))
            if self.fade_pos >= self.fade_blocks:
                self.fade_from = None
            return out

        others = [n for n in sorted(snrs) if n != self.current]
        best = max(others, key=val, default=None)
        if best is not None and val(best) > val(self.current) + self.hyst_db:
            if best == self.challenger:
                self.challenge += 1
            else:
                self.challenger, self.challenge = best, 1
            if self.challenge >= self.hold_blocks:
                self.fade_from, self.current = self.current, best
                self.fade_pos = 0
                self.challenger = None
                return self.step(snrs)
        else:
            self.challenger = None
        return [(self.current, 1.0, 1.0)]


def mix(parts: list[tuple[array, float, float]], n: int = BLOCK) -> array:
    """Legger sammen blokker med forsterkning som glir fra g0 til g1."""
    if len(parts) == 1 and parts[0][1] == parts[0][2] == 1.0:
        return array("h", parts[0][0])
    acc = [0.0] * n
    for samples, g0, g1 in parts:
        step = (g1 - g0) / n
        for i in range(n):
            acc[i] += samples[i] * (g0 + step * i)
    return array("h", (max(-32768, min(32767, int(v))) for v in acc))


# --------------------------------------------------------------------------
# Én mottaker


class Timeline:
    """Lyden fra én mottaker, og når hver sample ble tatt opp.

    Tidskoden sier når første sample i en bestemt MP3-ramme ble tatt opp.
    Dekoderen gir nøyaktig like mange samples per ramme, så vi vet hvilken
    dekodet sample det er. Medianen over de siste blokkene gir tida til
    dekodet sample 0 (``epoch``), og dermed til alle de andre.
    """

    def __init__(self, rate: int = RATE):
        self.rate = rate
        self.lock = threading.Lock()
        self.pcm = array("h")
        self.base = 0  # indeksen til pcm[0]
        self.marks: deque = deque(maxlen=EPOCH_EVENTS)  # (dekodet indeks, tid)
        self.snrs: deque = deque(maxlen=60)  # (tid, snr)
        self.cursor: Optional[int] = None
        self._epoch: Optional[float] = None

    @property
    def decoded(self) -> int:
        return self.base + len(self.pcm)

    def add_pcm(self, samples: array) -> None:
        with self.lock:
            self.pcm.extend(samples)
            extra = len(self.pcm) - int(BUFFER_S * self.rate)
            if extra > self.rate:
                del self.pcm[:extra]
                self.base += extra

    def add_mark(self, index: int, t: float, snr: Optional[float]) -> None:
        with self.lock:
            self.marks.append((index, t))
            self.snrs.append((t, snr))
            self._epoch = None

    def epoch(self) -> Optional[float]:
        """Tida til dekodet sample 0, som median over de siste blokkene."""
        if self._epoch is None and self.marks:
            self._epoch = statistics.median(t - i / self.rate for i, t in self.marks)
        return self._epoch

    def newest(self) -> Optional[float]:
        with self.lock:
            e = self.epoch()
            return None if e is None else e + self.decoded / self.rate

    def latest_snr(self) -> Optional[float]:
        with self.lock:
            return self.snrs[-1][1] if self.snrs else None

    def snr_at(self, t: float) -> Optional[float]:
        with self.lock:
            best = None
            for ts, snr in self.snrs:
                if ts <= t:
                    best = snr
            return best

    def _index(self, t: float) -> Optional[int]:
        e = self.epoch()
        return None if e is None else round((t - e) * self.rate)

    def has(self, t: float, n: int = BLOCK) -> bool:
        with self.lock:
            i = self._index(t)
            return i is not None and i >= self.base and i + n <= self.decoded

    def read(self, t: float, n: int = BLOCK) -> Optional[array]:
        with self.lock:
            i = self._index(t)
            if i is None:
                return None
            if self.cursor is None or abs(self.cursor - i) > RESYNC:
                self.cursor = i
            c = self.cursor
            if c < self.base or c + n > self.decoded:
                self.cursor = None
                return None
            self.cursor = c + n
            return self.pcm[c - self.base:c - self.base + n]


class Input:
    """Lytter på én mottakerstrøm hos Icecast og dekoder den med ffmpeg."""

    def __init__(self, base_url: str, mount: str):
        self.mount = mount
        self.call = call_from_tag(INPUT_RE.match(mount).group(2))
        self.url = f"{base_url}/{mount}"
        self.timeline = Timeline()
        self.name = ""  # icy-name, navnet på ringen
        self.alive = True
        self.connected_at = time.monotonic()
        threading.Thread(target=self._run, name=f"inn {mount}", daemon=True).start()

    def _run(self) -> None:
        dec = None
        try:
            req = urllib.request.Request(self.url, headers={"User-Agent": "RingSDR-mikser"})
            resp = urllib.request.urlopen(req, timeout=15)
            self.name = resp.headers.get("icy-name", "") or ""
            dec = subprocess.Popen(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-fflags", "+nobuffer",
                 "-probesize", "32", "-analyzeduration", "0", "-f", "mp3", "-i", "pipe:0",
                 "-f", "s16le", "-ac", "1", "-ar", str(RATE), "-flush_packets", "1", "pipe:1"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            threading.Thread(target=self._decoded, args=(dec,), daemon=True).start()
            log.info("lytter på %s (%s)", self.mount, self.call)
            splitter = tidskode.FrameSplitter()
            reader = tidskode.BlockReader()
            starts: deque = deque(maxlen=tidskode.BLOCK_FRAMES)  # dekodet indeks per ramme
            decoded = 0.0  # dekodede samples så langt, regnet fra rammene
            tl = self.timeline
            blocks = 0
            while True:
                data = resp.read1(4096)
                if not data:
                    break
                out = bytearray()
                for frame, info in splitter.feed(data):
                    starts.append(round(decoded))
                    decoded += info.samples * RATE / info.sample_rate
                    out += frame
                    hit = reader.push(tidskode.get_bit(frame))
                    if hit is None:
                        continue
                    _, ms, snr = hit
                    now = time.time()
                    t = tidskode.unwrap_ms(ms, now)
                    if abs(t - now) > 120:
                        continue  # tilfeldig treff eller feil klokke
                    tl.add_mark(starts[0], t, snr)  # blokka startet 64 rammer tilbake
                    blocks += 1
                    if blocks == 1:
                        log.info("%s: fant tidskoden", self.mount)
                if out:
                    dec.stdin.write(out)
                    dec.stdin.flush()
        except Exception as e:
            log.warning("%s: %s", self.mount, e)
        finally:
            self.alive = False
            if dec is not None:
                dec.kill()
            log.info("%s er borte", self.mount)

    def _decoded(self, dec: subprocess.Popen) -> None:
        fd = dec.stdout.fileno()
        rest = b""
        while True:
            chunk = os.read(fd, 8192)
            if not chunk:
                return
            data = rest + chunk
            whole = len(data) // 2 * 2
            rest = data[whole:]
            samples = array("h", data[:whole])
            if sys.byteorder == "big":
                samples.byteswap()
            self.timeline.add_pcm(samples)


# --------------------------------------------------------------------------
# Én frekvens


class Icecast:
    def __init__(self, url: str, password: str):
        self.url = url.rstrip("/")
        self.password = password

    def sources(self) -> dict[str, dict]:
        """Aktive mountpoints i Icecast, med det status-json.xsl sier om dem."""
        with urllib.request.urlopen(f"{self.url}/status-json.xsl", timeout=10) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        sources = data.get("icestats", {}).get("source", [])
        if isinstance(sources, dict):
            sources = [sources]
        return {urllib.parse.urlparse(s.get("listenurl", "")).path.lstrip("/"): s for s in sources}

    def set_title(self, mount: str, title: str) -> None:
        q = urllib.parse.urlencode({"mount": "/" + mount, "mode": "updinfo",
                                    "song": title, "charset": "UTF-8"})
        auth = base64.b64encode(f"source:{self.password}".encode()).decode()
        req = urllib.request.Request(f"{self.url}/admin/metadata?{q}",
                                     headers={"Authorization": "Basic " + auth})
        try:
            urllib.request.urlopen(req, timeout=5).read()
        except Exception as e:
            log.debug("klarte ikke å sette tittel på %s: %s", mount, e)

    def source_url(self, mount: str) -> str:
        host = urllib.parse.urlparse(self.url).netloc
        return f"icecast://source:{self.password}@{host}/{mount}"


class FreqMixer:
    """Mikser alle mottakerne på én frekvens til ``<kHz>.mp3``."""

    def __init__(self, freq: str, icecast: Icecast, delay: float, bitrate: str = "64k"):
        self.freq = freq
        self.mount = f"{freq}.mp3"
        self.icecast = icecast
        self.delay = delay
        self.bitrate = bitrate
        self.inputs: dict[str, Input] = {}
        self.selector = Selector()
        self.stopped = False
        self.empty_since: Optional[float] = None
        threading.Thread(target=self._run, name=f"miks {self.mount}", daemon=True).start()

    def update(self, mounts: list[str]) -> None:
        # Ny dict hver gang, så mikse-tråden aldri ser en halvferdig en.
        keep = {m: i for m, i in self.inputs.items() if i.alive}
        for m in mounts:
            if m not in keep:
                keep[m] = Input(self.icecast.url, m)
        self.inputs = keep

    def _encoder(self) -> subprocess.Popen:
        names = [i.name for i in list(self.inputs.values()) if i.name]
        return subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "warning",
             "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0",
             "-c:a", "libmp3lame", "-b:a", self.bitrate, "-ar", str(RATE), "-flush_packets", "1",
             "-ice_name", names[0] if names else f"RingSDR {self.mount}",
             "-content_type", "audio/mpeg", "-f", "mp3", self.icecast.source_url(self.mount)],
            stdin=subprocess.PIPE)

    def _run(self) -> None:
        enc: Optional[subprocess.Popen] = None
        t_out: Optional[float] = None
        next_tick = time.monotonic()
        last_check = 0.0
        clock_fix = 0.0
        last_title = ""
        title_at = 0.0
        enc_started = 0.0
        silence = array("h", bytes(2 * BLOCK))
        while not self.stopped:
            inputs = [i for i in list(self.inputs.values()) if i.alive]
            newest = [n for n in (i.timeline.newest() for i in inputs) if n is not None]
            if not newest:
                # Ingen mottaker med tidsstempel ennå (eller ingen igjen).
                if enc is not None and self.empty_since and time.monotonic() - self.empty_since > 20:
                    log.info("stopper %s: ingen mottakere", self.mount)
                    enc.kill()
                    enc = None
                    t_out = None
                self.empty_since = self.empty_since or time.monotonic()
                time.sleep(0.2)
                next_tick = time.monotonic()
                continue
            self.empty_since = None

            # Tidslinjen følger klokka (NTP) med fast forsinkelse, så den ikke
            # hopper når mottakere kommer og går. Går klokka her mye feil i
            # forhold til mottakerne, retter vi for det.
            now = time.monotonic()
            if now - last_check > 5.0:
                last_check = now
                ahead = max(newest) - time.time()
                if abs(ahead - clock_fix) > 2.0:
                    clock_fix = ahead
                    log.warning("%s: klokka her går %.1f s feil i forhold til mottakerne. "
                                "Er NTP slått på?", self.mount, -ahead)
                for i in inputs:
                    n = i.timeline.newest()
                    if n is not None and n < time.time() + clock_fix - self.delay + 0.1:
                        log.warning("%s: %s henger for langt etter (%.1f s), sett "
                                    "MIKSER_FORSINKELSE høyere", self.mount, i.call,
                                    time.time() + clock_fix - n)
            target = time.time() + clock_fix - self.delay
            if t_out is None or abs(t_out - target) > 0.1:
                t_out = target

            if enc is None or enc.poll() is not None:
                if enc is not None:
                    log.warning("%s: koderen stoppet (er mountpointet opptatt?), prøver igjen om 10 s",
                                self.mount)
                    time.sleep(10)
                    next_tick = time.monotonic()
                log.info("starter %s", self.mount)
                enc = self._encoder()
                enc_started = time.monotonic()
                last_title = ""

            avail = {i.call: i for i in inputs if i.timeline.has(t_out)}
            plan = self.selector.step({c: i.timeline.snr_at(t_out) for c, i in avail.items()})
            parts = []
            for call, g0, g1 in plan:
                samples = avail[call].timeline.read(t_out)
                if samples is not None and len(samples) == BLOCK:
                    parts.append((samples, g0, g1))
            block = mix(parts) if parts else silence
            if sys.byteorder == "big":
                block.byteswap()
            try:
                enc.stdin.write(block.tobytes())
                enc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass

            # Tittelen settes når den endrer seg og hvert halve minutt, men ikke
            # før koderen har rukket å koble til.
            title = self._title(avail)
            mono = time.monotonic()
            if mono - enc_started > 3 and (title != last_title or mono - title_at > 30):
                last_title, title_at = title, mono
                threading.Thread(target=self.icecast.set_title, args=(self.mount, title),
                                 daemon=True).start()

            t_out += BLOCK / RATE
            next_tick += BLOCK / RATE
            wait = next_tick - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            elif wait < -0.5:
                next_tick = time.monotonic()
        if enc is not None:
            enc.kill()

    def status(self, sources: dict[str, dict]) -> dict:
        """Status for statussiden: valgt mottaker, SNR og forsinkelse per mottaker."""
        now = time.time()
        receivers = []
        for i in sorted(list(self.inputs.values()), key=lambda x: x.call):
            if not i.alive:
                continue
            newest = i.timeline.newest()
            lag = None if newest is None else round(max(0.0, now - newest), 2)
            receivers.append({
                "call": i.call,
                "mount": i.mount,
                "timecode": newest is not None,
                "snr_db": i.timeline.latest_snr(),
                "lag_s": lag,
                "usable": lag is not None and lag < self.delay,
                "selected": i.call == self.selector.current,
                "listeners": sources.get(i.mount, {}).get("listeners"),
                "listen_delay_s": None if lag is None else round(lag + LISTENER_EXTRA_S, 1),
            })
        out = sources.get(self.mount, {})
        return {
            "freq_khz": self.freq,
            "mount": self.mount,
            "live": self.mount in sources,
            "mixed": True,
            "selected": self.selector.current,
            "listeners": out.get("listeners"),
            "listen_delay_s": round(self.delay + LISTENER_EXTRA_S, 1),
            "receivers": receivers,
        }

    def _title(self, avail: dict[str, Input]) -> str:
        cur = self.selector.current
        if cur is None:
            return ""
        if len(avail) > 1:
            return f"Mottaker {cur} (av {len(avail)})"
        return f"Mottaker {cur}"


def read_password(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        hit = re.search(r"<source-password>([^<]+)</source-password>", f.read())
    if not hit:
        raise SystemExit(f"fant ikke <source-password> i {path}")
    return hit.group(1).strip()


def build_status(mixers: dict, sources: dict[str, dict], delay: float) -> dict:
    """Hele statusen: én rad per frekvens som strømmes nå."""
    rings = [m.status(sources) for _, m in sorted(mixers.items())]
    for mount, src in sorted(sources.items()):
        hit = PLAIN_RE.match(mount)
        if hit and hit.group(1) not in mixers:
            # Én mottaker som sender rett til <kHz>.mp3, uten mikser.
            rings.append({"freq_khz": hit.group(1), "mount": mount, "live": True, "mixed": False,
                          "selected": None, "listeners": src.get("listeners"),
                          "listen_delay_s": None, "receivers": []})
    return {
        "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "delay_s": delay,
        "rings": rings,
    }


def write_status(path: str, status: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, separators=(",", ":"))
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s mikser: %(message)s")
    url = os.environ.get("MIKSER_ICECAST", "http://icecast:8000")
    password = os.environ.get("ICECAST_PASSORD") or read_password(
        os.environ.get("MIKSER_ICECAST_XML", "/etc/icecast2/icecast.xml"))
    delay = float(os.environ.get("MIKSER_FORSINKELSE", "1.5"))
    icecast = Icecast(url, password)
    mixers: dict[str, FreqMixer] = {}
    status_path = os.environ.get("MIKSER_STATUS", "/status/ringsdr-status.json")
    log.info("ser etter mottakerstrømmer (<kHz>-<kallesignal>.mp3) hos %s", url)
    while True:
        try:
            sources = icecast.sources()
            groups = group_inputs(sources)
        except Exception as e:
            log.warning("status-json.xsl: %s", e)
            sources, groups = {}, None
        if groups is not None:
            for freq, mounts in groups.items():
                if freq not in mixers:
                    mixers[freq] = FreqMixer(freq, icecast, delay)
                mixers[freq].update(mounts)
            for freq in list(mixers):
                m = mixers[freq]
                if freq not in groups:
                    m.update([])
                if not m.inputs and m.empty_since and time.monotonic() - m.empty_since > 30:
                    m.stopped = True
                    del mixers[freq]
        if status_path:
            try:
                write_status(status_path, build_status(mixers, sources, delay))
            except OSError as e:
                log.debug("klarte ikke å skrive %s: %s", status_path, e)
        time.sleep(STATUS_EVERY_S)


if __name__ == "__main__":
    sys.exit(main())
