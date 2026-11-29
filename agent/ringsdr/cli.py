"""Kommandolinje: vis dagens ringer fra ringqso.no.

    python -m ringsdr today            # dagens ringer
    python -m ringsdr active           # ringene som pågår, med deltakere
    python -m ringsdr ring 12          # én ring i dag
    python -m ringsdr today --watch    # oppdater fortløpende (minst hvert 5. s)
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone

from .plan import RingSession, parse_session, parse_sessions
from .ringqso import DEFAULT_BASE_URL, MIN_INTERVAL_S, RingQSOClient, RingQSOError

STATUS_NO = {"planned": "planlagt", "active": "pågår", "ended": "avsluttet"}


def format_sessions(sessions: list[RingSession], now: datetime) -> str:
    if not sessions:
        return "Ingen ringer i dag."
    lines = [f"{'Tid':<6}{'Frekvens':>12}  {'Modus':<10}{'Status':<11}{'Lytt':<5}Ring"]
    for s in sessions:
        freq = f"{s.freq_hz / 1e6:.3f} MHz" if s.freq_hz else "?"
        mode = s.mode + (f" ({s.radiod_mode})" if s.radiod_mode and s.radiod_mode != s.mode.lower() else "")
        listen = "ja" if s.should_listen(now) else ("nei*" if s.freq_hz and not s.in_range else "")
        status = STATUS_NO.get(s.status, s.status)
        lines.append(f"{s.start_time:<6}{freq:>12}  {mode:<10}{status:<11}{listen:<5}{s.name} (#{s.ring_id})")
    if any(s.freq_hz and not s.in_range for s in sessions):
        lines.append("* Utenfor 1–30 MHz. Mottakeren dekker ikke frekvensen, så ringen får ingen stream.")
    return "\n".join(lines)


def format_detail(data: dict) -> str:
    s = parse_session(data)
    out = [f"{s.name} (#{s.ring_id}) {s.date} {s.start_time}: {STATUS_NO.get(s.status, s.status)}"]
    if data.get("message"):
        out.append(f"Beskjed: {data['message']}")
    current = data.get("current") or {}
    if current:
        out.append(f"Prater nå: {current.get('callsign', '')} {current.get('name', '')}".rstrip())
    for p in data.get("participants") or []:
        mark = "QRT" if p.get("qrt") else ("  >" if current and p.get("id") == current.get("id") else "")
        out.append(
            f"{mark:>4} {p.get('position', ''):>3}. {p.get('callsign', ''):<10}"
            f"{p.get('name', '') or ''} {('(' + p['qth'] + ')') if p.get('qth') else ''}".rstrip()
        )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ringsdr", description="Les ringer fra ringqso.no")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--path-param", action="store_true", help="bruk v1.php?path=... i stedet for v1.php/...")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("today", "active"):
        p = sub.add_parser(name)
        p.add_argument("--watch", action="store_true")
        p.add_argument("--interval", type=float, default=MIN_INTERVAL_S)
    p = sub.add_parser("ring")
    p.add_argument("ring_id", type=int)
    p.add_argument("date", nargs="?", default="today")
    p.add_argument("--watch", action="store_true")
    p.add_argument("--interval", type=float, default=MIN_INTERVAL_S)
    args = ap.parse_args(argv)

    interval = max(args.interval, MIN_INTERVAL_S)
    client = RingQSOClient(args.base_url, use_path_param=args.path_param, min_interval=interval)

    def render() -> str:
        now = datetime.now(timezone.utc)
        if args.cmd == "today":
            return format_sessions(parse_sessions(client.today()), now)
        if args.cmd == "active":
            items = client.active()
            return "\n\n".join(format_detail(i) for i in items) or "Ingen ringer pågår nå."
        return format_detail(client.ring_session(args.ring_id, args.date))

    last = None
    while True:
        try:
            text = render()
        except RingQSOError as e:
            text = f"Feil fra ringqso.no ({e.status}): {e}"
            if not args.watch:
                print(text, file=sys.stderr)
                return 1
        except OSError as e:
            text = f"Får ikke kontakt med ringqso.no: {e}"
            if not args.watch:
                print(text, file=sys.stderr)
                return 1
        if text != last:
            if args.watch and last is not None:
                print(f"\n--- {datetime.now().strftime('%H:%M:%S')} ---")
            print(text, flush=True)
            last = text
        if not args.watch:
            return 0
        time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main())
