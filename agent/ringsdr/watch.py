"""Holder dagens ringer og statusen deres oppdatert med så få forespørsler som mulig.

* Dagens ringer (``/today``) hentes hvert 10. minutt.
* Om en ring er startet eller avsluttet, sjekkes hvert minutt med ``/active``.
* Hver runde sender bare én forespørsel. Er det tid for ``/today``, hentes den
  i stedet for ``/active``, fordi den også har statusen til alle ringene.
* Flyttes en ring til en annen frekvens mens den pågår, står den nye
  frekvensen i ``/active``. Da følger strømmen med innen et minutt.
* Når en ring vi så som aktiv er avsluttet, husker vi tidspunktet
  (``ended_at``), så strømmen kan gå 30 minutter til. API-et har ingen
  sluttid.
"""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import Callable, Optional

from .plan import RingSession, parse_session, parse_sessions
from .ringqso import RingQSOClient

TODAY_INTERVAL_S = 600.0  # dagens ringer
STATUS_INTERVAL_S = 60.0  # om ringene pågår


def merge_active(sessions: list[RingSession], active: list[RingSession],
                 now: Optional[datetime] = None) -> list[RingSession]:
    """Oppdater statusen etter svaret fra /active.

    Ringer i /active pågår, og frekvens og modus tas derfra, så en ring som
    flyttes underveis, følges. Mangler feltene, beholdes de vi har. En ring vi trodde pågikk, men som ikke er der
    lenger, er avsluttet (``ended_at`` blir ``now``). Planlagte ringer som
    ikke er startet, er uendret.
    """
    active_by_id = {s.ring_id: s for s in active}
    out = []
    for s in sessions:
        a = active_by_id.get(s.ring_id)
        if a is not None:
            out.append(replace(s, status="active", freq_hz=a.freq_hz or s.freq_hz, mode=a.mode or s.mode))
        elif s.status == "active":
            out.append(replace(s, status="ended", ended_at=s.ended_at or now))
        else:
            out.append(s)
    known = {s.ring_id for s in sessions}
    out.extend(a for a in active if a.ring_id not in known)
    return out


def carry_over(old: list[RingSession], new: list[RingSession], now: datetime) -> list[RingSession]:
    """Ta vare på sluttidene vi har sett når /today hentes på nytt.

    En ring som var aktiv sist og nå er avsluttet, fikk sluttid ``now``.
    En ring vi aldri så aktiv, får ingen sluttid og strømmes ikke etterpå.
    """
    before = {(s.ring_id, s.date): s for s in old}
    out = []
    for s in new:
        prev = before.get((s.ring_id, s.date))
        if s.status == "ended" and s.ended_at is None and prev is not None:
            if prev.ended_at is not None:
                s = replace(s, ended_at=prev.ended_at)
            elif prev.status == "active":
                s = replace(s, ended_at=now)
        out.append(s)
    return out


class RingWatcher:
    def __init__(
        self,
        client: RingQSOClient,
        *,
        today_interval: float = TODAY_INTERVAL_S,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        self.client = client
        self.today_interval = today_interval
        self._clock = clock
        self._wall = wall
        self.sessions: list[RingSession] = []
        self._today_at: Optional[float] = None

    def poll(self) -> list[RingSession]:
        """Én forespørsel: /today hvis det er 10 min siden sist, ellers /active."""
        now = self._clock()
        if self._today_at is None or now - self._today_at >= self.today_interval:
            self.sessions = carry_over(self.sessions, parse_sessions(self.client.today()), self._wall())
            self._today_at = now
        else:
            active = [parse_session(i) for i in self.client.active() if isinstance(i, dict)]
            self.sessions = merge_active(self.sessions, active, self._wall())
        return self.sessions
