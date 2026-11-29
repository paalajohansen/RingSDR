"""Skru radioen av når ingen ring går, og på igjen i god tid før neste.

«Radioen» er radiod (systemd-tjenesten ``radiod@ringsdr-hf``) og, hvis USB-
huben støtter det, strømmen til RX-888 over USB med ``uhubctl``.

Reglene (se docs/strom.md):

* **Oppvarming:** Radioen skrus på ``warmup`` (10 min) før en ring starter,
  så RX-888 har fått fastvare og radiod er klar lenge før kanalen stilles inn
  5 minutter før start.
* **Nedetid:** Når siste ring er avsluttet, står radioen på i ``linger``
  (15 min) til, i tilfelle ringen fortsetter eller noen starter den på nytt.
* **Ikke av og på hele tiden:** Radioen skrus bare av hvis den får stå av i
  minst ``min_off`` (30 min) før neste oppvarming.
* **Trygt ved feil:** Får agenten ikke hentet planen, brukes forrige plan. Er
  planen for gammel eller har vi aldri fått noen, skrus radioen på. Det er
  bedre å bruke litt strøm enn å miste en ring.
"""

from __future__ import annotations

import logging
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional, Sequence

from .plan import RingSession

log = logging.getLogger("ringsdr.power")

# USB-ID-ene til RX-888 (Cypress FX3). Uten fastvare melder den seg som
# bootloader (00f3). Når radiod har lastet fastvaren, kommer den tilbake som
# 00f1.
RX888_VENDOR = "04b4"
RX888_BOOTLOADER = "00f3"
RX888_RUNNING = "00f1"


@dataclass(frozen=True)
class PowerPolicy:
    warmup: timedelta = timedelta(minutes=10)
    linger: timedelta = timedelta(minutes=15)
    min_off: timedelta = timedelta(minutes=30)
    # Hvor gammel planen kan være før vi ikke stoler på den lenger.
    stale_after: timedelta = timedelta(hours=2)


@dataclass(frozen=True)
class Decision:
    on: bool
    reason: str


def next_start(sessions: Sequence[RingSession], now: datetime) -> Optional[RingSession]:
    """Første ring innenfor 1–30 MHz som ikke har startet ennå."""
    upcoming = [
        s for s in sessions
        if s.in_range and s.status == "planned" and s.start is not None and s.start > now
    ]
    return min(upcoming, key=lambda s: s.start) if upcoming else None


def decide(
    sessions: Sequence[RingSession],
    now: datetime,
    *,
    radio_on: bool,
    last_needed: Optional[datetime],
    policy: PowerPolicy = PowerPolicy(),
) -> Decision:
    """Skal radioen stå på nå? Ren funksjon, så den er lett å teste.

    ``last_needed`` er siste gang en ring trengte radioen (``should_listen``).
    """
    listening = [s for s in sessions if s.should_listen(now)]
    if listening:
        names = ", ".join(s.name or f"#{s.ring_id}" for s in listening)
        return Decision(True, f"lytter på {names}")

    nxt = next_start(sessions, now)
    until_warmup = (nxt.start - policy.warmup - now) if nxt else None
    if nxt and until_warmup <= timedelta(0):
        return Decision(True, f"varmer opp før {nxt.name or nxt.ring_id} kl. {nxt.start_time}")

    if not radio_on:
        if nxt:
            return Decision(False, f"av til {_hhmm(nxt.start - policy.warmup)} ({nxt.name} kl. {nxt.start_time})")
        return Decision(False, "av, ingen flere ringer i dag")

    if last_needed is not None and now < last_needed + policy.linger:
        return Decision(True, f"nedetid etter ring, av tidligst {_hhmm(last_needed + policy.linger)}")
    if until_warmup is not None and until_warmup < policy.min_off:
        mins = int(until_warmup.total_seconds() // 60)
        return Decision(True, f"står på, {nxt.name} varmes opp om {mins} min (for kort til å skru av)")
    if nxt:
        return Decision(False, f"skrur av til {_hhmm(nxt.start - policy.warmup)} ({nxt.name} kl. {nxt.start_time})")
    return Decision(False, "skrur av, ingen flere ringer i dag")


def _hhmm(dt: datetime) -> str:
    return dt.astimezone().strftime("%H:%M")


# --- Maskinvare ---------------------------------------------------------

Runner = Callable[[Sequence[str]], int]


def run_command(cmd: Sequence[str]) -> int:
    log.debug("kjører %s", " ".join(cmd))
    try:
        res = subprocess.run(list(cmd), capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.error("%s feilet: %s", cmd[0], e)
        return 127
    if res.returncode not in (0, 3) or res.stderr.strip():
        # systemctl is-active gir 3 når tjenesten står stille. Det er ikke en feil.
        log.debug("%s -> %s %s", " ".join(cmd), res.returncode, res.stderr.strip())
    return res.returncode


def rx888_state(sysfs: Path = Path("/sys/bus/usb/devices")) -> Optional[str]:
    """``"running"``, ``"bootloader"`` eller ``None`` om RX-888 ikke er på USB."""
    found = None
    try:
        entries = list(sysfs.iterdir())
    except OSError:
        return None
    for dev in entries:
        try:
            vendor = (dev / "idVendor").read_text().strip()
            product = (dev / "idProduct").read_text().strip()
        except OSError:
            continue
        if vendor != RX888_VENDOR:
            continue
        if product == RX888_RUNNING:
            return "running"
        if product == RX888_BOOTLOADER:
            found = "bootloader"
    return found


@dataclass
class Radio:
    """Starter og stopper radiod og eventuelt USB-strømmen til RX-888.

    Rekkefølgen er viktig: Strøm på USB, vent til RX-888 dukker opp, start
    radiod (som laster fastvaren), vent til RX-888 melder at fastvaren kjører.
    Av: stopp radiod først, så strømmen.
    """

    service: str = "radiod@ringsdr-hf"
    usb_hub: Optional[str] = None  # uhubctl -l, f.eks. "1-1"
    usb_port: Optional[str] = None  # uhubctl -p, f.eks. "2"
    enum_timeout: float = 30.0  # sekunder til RX-888 er på USB etter strøm på
    firmware_timeout: float = 60.0  # sekunder til fastvaren er lastet
    run: Runner = run_command
    usb_state: Callable[[], Optional[str]] = rx888_state
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic

    @property
    def controls_usb(self) -> bool:
        return bool(self.usb_hub and self.usb_port)

    def is_on(self) -> bool:
        return self.run(["systemctl", "is-active", "--quiet", self.service]) == 0

    def _uhubctl(self, action: str) -> bool:
        cmd = ["uhubctl", "-l", str(self.usb_hub), "-p", str(self.usb_port), "-a", action]
        if action == "off":
            cmd += ["-r", "10"]  # noen huber trenger flere forsøk før strømmen faktisk går
        ok = self.run(cmd) == 0
        if not ok:
            log.error("uhubctl klarte ikke å skru %s port %s på hub %s", action, self.usb_port, self.usb_hub)
        return ok

    def _wait_usb(self, want: Sequence[str], timeout: float) -> bool:
        deadline = self.monotonic() + timeout
        while True:
            if self.usb_state() in want:
                return True
            if self.monotonic() >= deadline:
                return False
            self.sleep(1.0)

    def power_on(self) -> bool:
        t0 = self.monotonic()
        if self.controls_usb:
            self._uhubctl("on")
            if not self._wait_usb(("bootloader", "running"), self.enum_timeout):
                log.error("RX-888 dukket ikke opp på USB innen %.0f s etter strøm på", self.enum_timeout)
        if self.run(["systemctl", "start", self.service]) != 0:
            log.error("klarte ikke å starte %s", self.service)
            return False
        if not self._wait_usb(("running",), self.firmware_timeout):
            log.warning("RX-888 melder ikke at fastvaren kjører etter %.0f s", self.firmware_timeout)
            return False
        log.info("radioen er på (%.0f s)", self.monotonic() - t0)
        return True

    def power_off(self) -> bool:
        ok = self.run(["systemctl", "stop", self.service]) == 0
        if not ok:
            log.error("klarte ikke å stoppe %s", self.service)
        if self.controls_usb:
            ok = self._uhubctl("off") and ok
        if ok:
            log.info("radioen er av")
        return ok


# --- Styring over tid ---------------------------------------------------

@dataclass
class PowerController:
    """Holder styr på tilstanden mellom hver runde og skrur radioen av og på."""

    radio: Radio
    policy: PowerPolicy = field(default_factory=PowerPolicy)
    dry_run: bool = False
    hold_file: Optional[Path] = None  # finnes fila, står radioen alltid på

    sessions: list = field(default_factory=list)
    plan_at: Optional[datetime] = None
    last_needed: Optional[datetime] = None
    radio_on: Optional[bool] = None

    def update_plan(self, sessions: Sequence[RingSession], now: datetime) -> None:
        self.sessions = list(sessions)
        self.plan_at = now

    def evaluate(self, now: datetime) -> Decision:
        if self.radio_on is None:
            self.radio_on = self.radio.is_on()
            if self.radio_on and self.last_needed is None:
                # Vi vet ikke hva som skjedde før agenten startet. Gi den
                # vanlig nedetid i stedet for å skru av med en gang.
                self.last_needed = now

        if self.hold_file is not None and self.hold_file.exists():
            return Decision(True, f"holdes på ({self.hold_file} finnes)")
        if self.plan_at is None:
            return Decision(True, "har ingen plan fra ringqso.no ennå, står på for sikkerhets skyld")
        if now - self.plan_at > self.policy.stale_after:
            return Decision(True, "planen er for gammel, står på for sikkerhets skyld")

        if any(s.should_listen(now) for s in self.sessions):
            self.last_needed = now
        return decide(self.sessions, now, radio_on=self.radio_on,
                      last_needed=self.last_needed, policy=self.policy)

    def step(self, now: datetime) -> Decision:
        d = self.evaluate(now)
        if d.on == self.radio_on:
            return d
        log.info("%s: %s", "PÅ" if d.on else "AV", d.reason)
        if self.dry_run:
            self.radio_on = d.on
            return d
        if d.on:
            self.radio.power_on()
            self.last_needed = self.last_needed or now
        else:
            self.radio.power_off()
        # Les tilstanden på nytt i stedet for å anta at det gikk bra.
        self.radio_on = self.radio.is_on()
        return d

