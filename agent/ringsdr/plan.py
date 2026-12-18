"""Gjør svar fra ringqso.no om til en lytteplan for radiod.

Svarene fra /today og /rings/{id}/{dato} leses forsiktig: feltene kan ligge
rett på objektet eller inne i et ``ring``-objekt, som i /rings/{id}/today.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

# Hvor lenge før starttid agenten stiller inn mottakeren og starter strømmen
# (Pål, 17.12.2026: 60 min, samtidig med WSPR. Var 15 min før.)
PRE_ROLL = timedelta(minutes=60)

# Hvor lenge strømmen går etter at ringen er avsluttet (Pål, 18.12.2026).
POST_ROLL = timedelta(minutes=30)

# En planlagt ring som ikke er startet så lenge etter starttid, får ikke lenger
# strøm (Pål, 18.12.2026: 1 time, var 3). Startes den senere, strømmes den
# som vanlig.
NO_SHOW_AFTER = timedelta(hours=1)

# RX-888 dekker bare 1–30 MHz (se maskinvare.md). Ringer utenfor dette
# området får ingen egen stream.
RECEIVER_RANGE_HZ = (1_000_000, 30_000_000)

# 60 m-kanalene brukes med USB, selv om båndet ligger under 10 MHz.
_BAND_60M_HZ = (5_250_000, 5_450_000)


@dataclass(frozen=True)
class RingSession:
    ring_id: int
    name: str
    date: str  # YYYY-MM-DD, norsk dato
    start_time: str  # HH:MM, norsk tid
    start: Optional[datetime]  # med tidssone
    freq_hz: Optional[int]
    mode: str  # slik ringqso.no oppgir den, f.eks. SSB eller FM
    status: str  # planned, active eller ended
    # Når ringen ble avsluttet. Fra API-et hvis det oppgir det, ellers første
    # gang agenten så at en aktiv ring var borte (se watch.py).
    ended_at: Optional[datetime] = None

    @property
    def radiod_mode(self) -> Optional[str]:
        return radiod_mode(self.mode, self.freq_hz)

    @property
    def in_range(self) -> bool:
        """Ligger ringen innenfor det mottakeren dekker (1–30 MHz)?"""
        lo, hi = RECEIVER_RANGE_HZ
        return self.freq_hz is not None and lo <= self.freq_hz <= hi

    def should_listen(self, now: datetime) -> bool:
        """Skal mottakeren være stilt inn på denne ringen nå?

        Ja fra 60 minutter før starttid, mens ringen pågår, og i 30 minutter
        etter at den er avsluttet. En planlagt ring som ikke er startet,
        lyttes på til 1 time etter starttid. Vet vi ikke når en avsluttet ring
        ble avsluttet (agenten så den aldri aktiv), lyttes det ikke. Ringer
        utenfor 1–30 MHz lyttes det aldri på.
        """
        if not self.in_range:
            return False
        if self.status == "active":
            return True
        if self.status == "ended":
            return self.ended_at is not None and now < self.ended_at + POST_ROLL
        if self.start is None:
            return False
        return self.start - PRE_ROLL <= now < self.start + NO_SHOW_AFTER

    @property
    def ssrc(self) -> Optional[int]:
        """Vi bruker frekvensen i Hz som SSRC (se lydstrom.md)."""
        return self.freq_hz


def radiod_mode(mode: str, freq_hz: Optional[int]) -> Optional[str]:
    """Oversett modus fra ringqso.no til en preset i radiod.

    SSB blir LSB under 10 MHz og USB over, unntatt 60 m, som er USB.
    """
    m = (mode or "").strip().upper()
    if m == "SSB":
        if freq_hz is None:
            return None
        lo, hi = _BAND_60M_HZ
        if lo <= freq_hz <= hi:
            return "usb"
        return "lsb" if freq_hz < 10_000_000 else "usb"
    if m in ("LSB", "USB", "FM", "AM", "CW"):
        return m.lower()
    return None


def parse_session(item: dict[str, Any]) -> RingSession:
    ring = item.get("ring") if isinstance(item.get("ring"), dict) else {}

    def pick(*keys: str) -> Any:
        for source in (item, ring):
            for key in keys:
                if source.get(key) not in (None, ""):
                    return source[key]
        return None

    ring_id = pick("ring_id") or ring.get("id") or item.get("id")
    return RingSession(
        ring_id=int(ring_id) if ring_id is not None else 0,
        name=str(pick("name", "ring_name") or ""),
        date=str(pick("date") or ""),
        start_time=str(pick("start_time") or ""),
        start=_parse_dt(pick("start")),
        freq_hz=_freq_hz(item, ring),
        mode=str(pick("mode") or ""),
        status=str(pick("status") or "planned"),
        ended_at=_parse_dt(pick("ended_at", "stopped_at")),
    )


def parse_sessions(items: list[dict[str, Any]]) -> list[RingSession]:
    sessions = [parse_session(i) for i in items if isinstance(i, dict)]
    far_future = datetime.max.replace(tzinfo=timezone.utc)
    return sorted(sessions, key=lambda s: (s.start or far_future, s.start_time))


def _freq_hz(*sources: dict[str, Any]) -> Optional[int]:
    for source in sources:
        if source.get("freq_hz") not in (None, ""):
            return int(source["freq_hz"])
        for key in ("freq_mhz", "frequency_mhz", "freq"):
            if source.get(key) not in (None, ""):
                return round(float(source[key]) * 1_000_000)
    return None


def _parse_dt(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None
