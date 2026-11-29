"""Holder dagens ringer og statusen deres oppdatert med så få forespørsler som mulig.

* Dagens ringer (``/today``) hentes hvert 10. minutt.
* Om en ring er startet eller avsluttet, sjekkes hvert minutt med ``/active``.
* Hver runde sender bare én forespørsel. Er det tid for ``/today``, hentes den
  i stedet for ``/active``, fordi den også har statusen til alle ringene.
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Callable, Optional

from .plan import RingSession, parse_session, parse_sessions
from .ringqso import RingQSOClient

TODAY_INTERVAL_S = 600.0  # dagens ringer
STATUS_INTERVAL_S = 60.0  # om ringene pågår


def merge_active(sessions: list[RingSession], active: list[RingSession]) -> list[RingSession]:
    """Oppdater statusen etter svaret fra /active.

    Ringer i /active pågår. En ring vi trodde pågikk, men som ikke er der
    lenger, er avsluttet. Planlagte ringer som ikke er startet, er uendret.
    """
    active_by_id = {s.ring_id: s for s in active}
    out = []
    for s in sessions:
        if s.ring_id in active_by_id:
            out.append(replace(s, status="active"))
        elif s.status == "active":
            out.append(replace(s, status="ended"))
        else:
            out.append(s)
    known = {s.ring_id for s in sessions}
    out.extend(a for a in active if a.ring_id not in known)
    return out


class RingWatcher:
    def __init__(
        self,
        client: RingQSOClient,
        *,
        today_interval: float = TODAY_INTERVAL_S,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.client = client
        self.today_interval = today_interval
        self._clock = clock
        self.sessions: list[RingSession] = []
        self._today_at: Optional[float] = None

    def poll(self) -> list[RingSession]:
        """Én forespørsel: /today hvis det er 10 min siden sist, ellers /active."""
        now = self._clock()
        if self._today_at is None or now - self._today_at >= self.today_interval:
            self.sessions = parse_sessions(self.client.today())
            self._today_at = now
        else:
            active = [parse_session(i) for i in self.client.active() if isinstance(i, dict)]
            self.sessions = merge_active(self.sessions, active)
        return self.sessions
