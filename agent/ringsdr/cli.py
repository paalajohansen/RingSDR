"""Kommandolinje: vis dagens ringer fra ringqso.no.

    python -m ringsdr today            # dagens ringer
    python -m ringsdr active           # ringene som pågår, med deltakere
    python -m ringsdr ring 12          # én ring i dag
    python -m ringsdr today --watch    # oppdater fortløpende (status hvert minutt)
    python -m ringsdr power            # vis om radioen skal stå på nå
    python -m ringsdr power --watch    # skru radioen av og på etter ringplanen
    python -m ringsdr power --watch --wspr   # det samme; WSPR går så lenge strømmen går
    python -m ringsdr power --watch --stream # og én Icecast-strøm per ring (3686.mp3 for 3686 kHz)
    python -m ringsdr wspr --call LB7PJ --grid <LOKATOR> --watch   # WSPR-spotter til wsprnet
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .plan import PRE_ROLL, RingSession, parse_session
from . import wspr
from .streams import DEFAULT_SCRIPT, StreamManager, launch_script
from .power import PowerController, PowerPolicy, Radio
from .watch import RingWatcher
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
    interval_help = "sekunder mellom hver forespørsel (60, og aldri mindre)"
    for name in ("today", "active"):
        p = sub.add_parser(name)
        p.add_argument("--watch", action="store_true")
        p.add_argument("--interval", type=float, default=MIN_INTERVAL_S, help=interval_help)
    p = sub.add_parser("ring")
    p.add_argument("ring_id", type=int)
    p.add_argument("date", nargs="?", default="today")
    p.add_argument("--watch", action="store_true")
    p.add_argument("--interval", type=float, default=MIN_INTERVAL_S, help=interval_help)
    p = sub.add_parser("power", help="skru radioen av når ingen ring går")
    p.add_argument("--watch", action="store_true", help="kjør fortløpende og skru radioen av og på")
    p.add_argument("--apply", action="store_true", help="gjør endringen én gang (uten --watch)")
    p.add_argument("--dry-run", action="store_true", help="bare logg hva som ville skjedd")
    p.add_argument("--interval", type=float, default=MIN_INTERVAL_S, help=interval_help)
    p.add_argument("--service", default="radiod@ringsdr-hf")
    p.add_argument("--wspr", action="store_true",
                   help="godtas av hensyn til gamle oppsett. WSPR går alltid så lenge radioen og strømmen går (se docs/wspr.md)")
    p.add_argument("--warmup", type=float, default=None,
                   help="minutter før start radioen skrus på (65: strømmen og kanalen starter 60 min før)")
    p.add_argument("--linger", type=float, default=None,
                   help="ekstra minutter radioen står på etter at siste strøm er stoppet (0). Strømmen går selv 30 min etter ringen")
    p.add_argument("--min-off", type=float, default=30, help="skru bare av hvis den får stå av minst så mange minutter (30)")
    p.add_argument("--hold-file", default="/run/ringsdr/radio-on",
                   help="finnes denne fila, står radioen alltid på (tom streng skrur av funksjonen)")
    p.add_argument("--stream", action="store_true",
                   help="send hver ring til Icecast, med frekvensen i kHz som mountpoint (se docs/lydstrom.md)")
    p.add_argument("--stream-script", default=str(DEFAULT_SCRIPT), help="skriptet som lager én strøm")
    p = sub.add_parser("wspr", help="last opp WSPR-spotter fra mottakeren til wsprnet.org")
    p.add_argument("--call", help="kallesignalet til mottakerstasjonen (påkrevd uten --dry-run)")
    p.add_argument("--grid", help="lokatoren til mottakeren, 4 eller 6 tegn (påkrevd uten --dry-run)")
    p.add_argument("--dir", default=str(wspr.DEFAULT_DIR), help="mappa wspr-decoded skriver til")
    p.add_argument("--state", default=str(wspr.DEFAULT_STATE), help="hvor langt vi har lest i hver fil")
    p.add_argument("--url", default=wspr.WSPRNET_URL)
    p.add_argument("--watch", action="store_true", help="kjør fortløpende")
    p.add_argument("--dry-run", action="store_true", help="vis spottene i stedet for å laste dem opp")
    p.add_argument("--every", type=float, default=30, help="sekunder mellom hver titt i filene (30)")
    args = ap.parse_args(argv)
    if args.cmd == "wspr":
        return wspr_main(ap, args)
    if args.interval < MIN_INTERVAL_S:
        ap.error(f"--interval kan ikke være under {MIN_INTERVAL_S:.0f} sekunder. API-et skal ikke spørres oftere.")

    if args.cmd == "power":
        return power_main(args)

    interval = args.interval
    client = RingQSOClient(args.base_url, use_path_param=args.path_param, min_interval=interval)
    watcher = RingWatcher(client)

    def render() -> str:
        now = datetime.now(timezone.utc)
        if args.cmd == "today":
            return format_sessions(watcher.poll(), now)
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
    warmup = args.warmup if args.warmup is not None else 65
    linger = args.linger if args.linger is not None else 0
    policy = PowerPolicy(
        warmup=timedelta(minutes=warmup),
        linger=timedelta(minutes=linger),
        min_off=timedelta(minutes=args.min_off),
    )
    if policy.warmup < PRE_ROLL:
        print(f"--warmup må være minst {PRE_ROLL.total_seconds() / 60:.0f} minutter, ellers er ikke radioen klar når kanalen stilles inn",
              file=sys.stderr)
        return 2
    interval = args.interval
    client = RingQSOClient(args.base_url, use_path_param=args.path_param, min_interval=interval)
    watcher = RingWatcher(client)
    ctl = PowerController(
        radio=Radio(service=args.service),
        policy=policy,
        dry_run=args.dry_run or not (args.watch or args.apply),
        hold_file=Path(args.hold_file) if args.hold_file else None,
    )
    log = logging.getLogger("ringsdr.power")
    # systemctl stop sender SIGTERM. Gjør det om til SystemExit, så finally
    # under får stoppet strømmene.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    streams = None
    if args.stream and not os.environ.get("ICECAST_PASSORD") and not ctl.dry_run:
        # En ny stasjon kan settes opp uten passord (bare WSPR). Da prøver vi
        # ikke å strømme, i stedet for å starte et skript som feiler hvert minutt.
        log.warning("ICECAST_PASSORD mangler i /etc/ringsdr/icecast.env, så ringene strømmes ikke "
                    "(sett det med scripts/sett-stasjon.sh --passord-stdin)")
    elif args.stream:
        streams = StreamManager(launch_script(Path(args.stream_script)), dry_run=ctl.dry_run,
                                receiver=os.environ.get("RINGSDR_MOTTAKER"))
    last_reason = None
    sessions = []
    try:
        while True:
            now = datetime.now(timezone.utc)
            try:
                sessions = watcher.poll()
                ctl.update_plan(sessions, now)
            except (RingQSOError, OSError, ValueError) as e:
                log.warning("fikk ikke hentet planen fra ringqso.no, bruker forrige: %s", e)
            if not (args.watch or args.apply):
                d = ctl.evaluate(now)
                state = "på" if ctl.radio_on else "av"
                print(f"Radioen er {state}. Skal være {'på' if d.on else 'av'}: {d.reason}")
                if streams is not None:
                    wanted = streams.step(sessions, now)
                    print("Strømmer nå: " + (", ".join(f"{m} ({s.title})" for m, s in wanted.items()) or "ingen"))
                return 0
            d = ctl.step(now)
            if d.reason != last_reason:
                log.info("radioen %s: %s", "på" if ctl.radio_on else "av", d.reason)
                last_reason = d.reason
            if not args.watch:
                return 0
            # API-et spørres én gang per runde. Strømmene sjekkes oftere, så en
            # strøm som dør, kommer raskt i gang igjen.
            deadline = time.monotonic() + interval
            while True:
                if streams is not None:
                    streams.step(sessions, datetime.now(timezone.utc))
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                time.sleep(min(5.0, left))
    finally:
        if streams is not None:
            streams.stop_all()


def wspr_main(ap: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    uploader = None
    if not args.dry_run:
        if not (args.call and args.grid):
            ap.error("wspr trenger --call og --grid (eller --dry-run)")
        try:
            uploader = wspr.WsprnetUploader(args.call, args.grid, url=args.url)
        except ValueError as e:
            ap.error(str(e))
    if args.every < 5:
        ap.error("--every kan ikke være under 5 sekunder")
    # --dry-run rører aldri tilstandsfila. Uten --watch viser den alt som ligger i
    # filene nå, så man ser at dekodingen virker. Med --watch bare nye spotter.
    reader = wspr.SpotReader(Path(args.dir), None if args.dry_run else Path(args.state),
                             from_start=args.dry_run and not args.watch)
    svc = wspr.WsprService(reader, uploader)
    while True:
        svc.step()
        if not args.watch:
            return 0
        time.sleep(args.every)


if __name__ == "__main__":
    raise SystemExit(main())
