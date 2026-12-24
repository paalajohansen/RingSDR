"""Én Icecast-strøm per ring, oppkalt etter frekvensen.

Mountpointet er frekvensen i kHz, for eksempel ``3686.mp3`` for 3686 kHz og
``3686.5.mp3`` for 3686,5 kHz. Da kan ringqso.no lage adressen selv ut fra
frekvensen til ringen, uten å spørre mottakeren. Det passer også med SSRC,
som er frekvensen i Hz (se docs/lydstrom.md).

Strømmen startes når ``should_listen`` sier ja, altså 60 minutter før
starttid eller når ringen startes, og stoppes 30 minutter etter at ringen
er avsluttet, eller 1 time etter starttid om den aldri startet. Går
to ringer på samme frekvens samtidig, deler de strømmen. Flyttes en ring til
en annen frekvens, stoppes den gamle strømmen og en ny startes på den nye.

Selve kjeden (tune, pcmrecord og ffmpeg) er ``scripts/ring-til-icecast.sh``.
Agenten starter ett skript per strøm og starter det på nytt hvis det dør.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Protocol, Sequence

from .plan import RingSession

log = logging.getLogger("ringsdr.stream")

DEFAULT_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ring-til-icecast.sh"
DEFAULT_RATE = 12000

# Venter så lenge før et skript som har dødd, startes igjen. Dobles for hver
# gang det dør raskt, opp til maks.
RESTART_MIN_S = 5.0
RESTART_MAX_S = 120.0
# Har strømmen gått så lenge, regnes den som frisk igjen.
HEALTHY_AFTER_S = 60.0


def mount_name(freq_hz: int, receiver: str | None = None) -> str:
    """Frekvensen i kHz som mountpoint: 3686000 → 3686.mp3, 3686500 → 3686.5.mp3.

    Med kallesignalet til mottakeren: 3686-lb7pj.mp3. Mikseren på NAS-en
    lager 3686.mp3 av alle mottakerne på frekvensen (docs/mikser.md).
    """
    khz, rest = divmod(int(freq_hz), 1000)
    text = str(khz) if rest == 0 else f"{khz}.{rest:03d}".rstrip("0")
    if receiver:
        text += "-" + receiver_tag(receiver)
    return f"{text}.mp3"


def receiver_tag(call: str) -> str:
    """LB7PJ → lb7pj, LA1ABC/P → la1abc_p. Bare a–z, 0–9 og _ i mountpointet."""
    return "".join(c if c.isalnum() else "_" for c in call.strip().lower())


@dataclass(frozen=True)
class StreamSpec:
    mount: str
    ssrc: int
    mode: str  # preset i radiod, f.eks. lsb
    title: str  # navnet på ringen(e), vises som stream-navn i Icecast


def wanted_streams(sessions: Sequence[RingSession], now,
                   receiver: str | None = None) -> dict[str, StreamSpec]:
    """Hvilke strømmer skal gå nå? Nøkkelen er mountpointet."""
    by_mount: dict[str, list[RingSession]] = {}
    for s in sessions:
        if s.should_listen(now) and s.freq_hz and s.radiod_mode:
            by_mount.setdefault(mount_name(s.freq_hz, receiver), []).append(s)
    out = {}
    for mount, rings in by_mount.items():
        first = rings[0]
        names = " / ".join(dict.fromkeys(r.name or f"Ring {r.ring_id}" for r in rings))
        out[mount] = StreamSpec(mount=mount, ssrc=first.freq_hz, mode=first.radiod_mode, title=names)
    return out


class Process(Protocol):
    def poll(self) -> Optional[int]: ...


Launcher = Callable[[StreamSpec], Process]
Stopper = Callable[[Process], None]


def launch_script(script: Path, rate: int = DEFAULT_RATE) -> Launcher:
    def launch(spec: StreamSpec) -> subprocess.Popen:
        env = dict(os.environ, RINGSDR_NAVN=spec.title)
        # Egen prosessgruppe, så vi kan stoppe hele røret (pcmrecord | ffmpeg).
        return subprocess.Popen(
            [str(script), str(spec.ssrc), spec.mount, str(rate), spec.mode],
            env=env, start_new_session=True,
        )
    return launch


def stop_process(proc, timeout: float = 5.0) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
    except ProcessLookupError:
        pass


@dataclass
class _Running:
    spec: StreamSpec
    proc: Optional[Process]
    started: float
    backoff: float = RESTART_MIN_S
    retry_at: float = 0.0


class StreamManager:
    """Starter og stopper strømmene etter planen. Kall ``step`` jevnlig."""

    def __init__(self, launch: Launcher, stop: Stopper = stop_process, *,
                 clock: Callable[[], float] = time.monotonic, dry_run: bool = False,
                 receiver: str | None = None):
        self.receiver = receiver or None
        self._launch = launch
        self._stop = stop
        self._clock = clock
        self.dry_run = dry_run
        self.running: dict[str, _Running] = {}

    def step(self, sessions: Sequence[RingSession], now) -> dict[str, StreamSpec]:
        wanted = wanted_streams(sessions, now, self.receiver)
        t = self._clock()

        for mount in list(self.running):
            r = self.running[mount]
            if mount not in wanted:
                log.info("stopper %s (%s): ringen er over eller flyttet", mount, r.spec.title)
                if r.proc is not None and not self.dry_run:
                    self._stop(r.proc)
                del self.running[mount]
            elif wanted[mount] != r.spec:
                # Ny modus eller nytt navn: start på nytt med riktige verdier.
                log.info("starter %s på nytt: %s", mount, wanted[mount].title)
                if r.proc is not None and not self.dry_run:
                    self._stop(r.proc)
                del self.running[mount]

        for mount, spec in wanted.items():
            r = self.running.get(mount)
            if r is None:
                log.info("starter %s: %s, %d Hz %s", mount, spec.title, spec.ssrc, spec.mode)
                self.running[mount] = _Running(spec, self._start(spec), t)
                continue
            if r.proc is None or r.proc.poll() is None:
                continue
            # Skriptet har dødd. Vent litt, og lenger hvis det dør igjen og igjen.
            if r.retry_at == 0.0:
                if t - r.started >= HEALTHY_AFTER_S:
                    r.backoff = RESTART_MIN_S
                r.retry_at = t + r.backoff
                log.warning("%s stoppet (kode %s), prøver igjen om %.0f s",
                            mount, r.proc.poll(), r.backoff)
            elif t >= r.retry_at:
                r.proc = self._start(spec)
                r.started = t
                r.retry_at = 0.0
                r.backoff = min(r.backoff * 2, RESTART_MAX_S)
        return wanted

    def stop_all(self) -> None:
        for r in self.running.values():
            if r.proc is not None and not self.dry_run:
                self._stop(r.proc)
        self.running.clear()

    def _start(self, spec: StreamSpec) -> Optional[Process]:
        if self.dry_run:
            return None
        return self._launch(spec)
