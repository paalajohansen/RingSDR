"""Kommandolinje: vis dagens ringer fra ringqso.no.

    python -m ringsdr today            # dagens ringer
    python -m ringsdr active           # ringene som pågår, med deltakere
    python -m ringsdr ring 12          # én ring i dag
    python -m ringsdr today --watch    # oppdater fortløpende (minst hvert 5. s)
    python -m ringsdr power            # vis om radioen skal stå på nå
    python -m ringsdr power --watch    # skru radioen av og på etter ringplanen
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .plan import RingSession, parse_session, parse_sessions
from .power import PowerController, PowerPolicy, Radio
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
    p = sub.add_parser("power", help="skru radioen av når ingen ring går")
    p.add_argument("--watch", action="store_true", help="kjør fortløpende og skru radioen av og på")
    p.add_argument("--apply", action="store_true", help="gjør endringen én gang (uten --watch)")
    p.add_argument("--dry-run", action="store_true", help="bare logg hva som ville skjedd")
    p.add_argument("--interval", type=float, default=60.0, help="sekunder mellom hver runde (60)")
    p.add_argument("--service", default="radiod@ringsdr-hf")
    p.add_argument("--usb-hub", help="uhubctl -l: huben RX-888 står i, f.eks. 1-1")
    p.add_argument("--usb-port", help="uhubctl -p: porten på huben, f.eks. 2")
    p.add_argument("--warmup", type=float, default=10, help="minutter før start radioen skrus på (10)")
    p.add_argument("--linger", type=float, default=15, help="minutter radioen står på etter siste ring (15)")
    p.add_argument("--min-off", type=float, default=30, help="skru bare av hvis den får stå av minst så mange minutter (30)")
    p.add_argument("--hold-file", default="/run/ringsdr/radio-on",
                   help="finnes denne fila, står radioen alltid på (tom streng skrur av funksjonen)")
    args = ap.parse_args(argv)

    if args.cmd == "power":
        return power_main(args)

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


def power_main(args: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if bool(args.usb_hub) != bool(args.usb_port):
        print("--usb-hub og --usb-port må brukes sammen", file=sys.stderr)
        return 2
    policy = PowerPolicy(
        warmup=timedelta(minutes=args.warmup),
        linger=timedelta(minutes=args.linger),
        min_off=timedelta(minutes=args.min_off),
    )
    if policy.warmup < timedelta(minutes=5):
        print("--warmup må være minst 5 minutter, ellers er ikke radioen klar når kanalen stilles inn",
              file=sys.stderr)
        return 2
    interval = max(args.interval, MIN_INTERVAL_S)
    client = RingQSOClient(args.base_url, use_path_param=args.path_param, min_interval=interval)
    ctl = PowerController(
        radio=Radio(service=args.service, usb_hub=args.usb_hub, usb_port=args.usb_port),
        policy=policy,
        dry_run=args.dry_run or not (args.watch or args.apply),
        hold_file=Path(args.hold_file) if args.hold_file else None,
    )
    log = logging.getLogger("ringsdr.power")
    last_reason = None
    while True:
        now = datetime.now(timezone.utc)
        try:
            ctl.update_plan(parse_sessions(client.today()), now)
        except (RingQSOError, OSError, ValueError) as e:
            log.warning("fikk ikke hentet planen fra ringqso.no, bruker forrige: %s", e)
        if not (args.watch or args.apply):
            d = ctl.evaluate(now)
            state = "på" if ctl.radio_on else "av"
            print(f"Radioen er {state}. Skal være {'på' if d.on else 'av'}: {d.reason}")
            return 0
        d = ctl.step(now)
        if d.reason != last_reason:
            log.info("radioen %s: %s", "på" if ctl.radio_on else "av", d.reason)
            last_reason = d.reason
        if not args.watch:
            return 0
        time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main())
