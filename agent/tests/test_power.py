import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ringsdr.plan import parse_session
from ringsdr.power import Decision, PowerController, PowerPolicy, Radio, decide, rx888_state

UTC = timezone.utc


def ring(ring_id, hhmm, status="planned", mhz=3.65, name=None, ended=None):
    return parse_session({
        "id": ring_id, "name": name or f"Ring {ring_id}", "date": "2026-11-29", "start_time": hhmm,
        "start": f"2026-11-29T{hhmm}:00+00:00", "freq_mhz": mhz, "mode": "SSB", "status": status,
        "ended_at": f"2026-11-29T{ended}:00+00:00" if ended else None,
    })


def at(hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 11, 29, h, m, tzinfo=UTC)


class DecideTest(unittest.TestCase):
    def d(self, sessions, now, radio_on, last_needed=None):
        return decide(sessions, at(now), radio_on=radio_on,
                      last_needed=at(last_needed) if last_needed else None).on

    def test_off_long_before_ring(self):
        self.assertFalse(self.d([ring(1, "19:00")], "17:00", radio_on=False))
        self.assertFalse(self.d([ring(1, "19:00")], "17:00", radio_on=True))

    def test_warmup_65_minutes_before(self):
        self.assertFalse(self.d([ring(1, "19:00")], "17:54", radio_on=False))
        self.assertTrue(self.d([ring(1, "19:00")], "17:55", radio_on=False))

    def test_wspr_policy_hour_before_and_after(self):
        wspr = PowerPolicy(warmup=timedelta(minutes=60), linger=timedelta(minutes=60))
        self.assertFalse(decide([ring(1, "19:00")], at("17:59"), radio_on=False, last_needed=None, policy=wspr).on)
        self.assertTrue(decide([ring(1, "19:00")], at("18:00"), radio_on=False, last_needed=None, policy=wspr).on)
        ended = [ring(1, "19:00", "ended")]
        self.assertTrue(decide(ended, at("20:59"), radio_on=True, last_needed=at("20:00"), policy=wspr).on)
        self.assertFalse(decide(ended, at("21:00"), radio_on=True, last_needed=at("20:00"), policy=wspr).on)

    def test_on_while_active_and_late_start(self):
        self.assertTrue(self.d([ring(1, "19:00", "active")], "20:30", radio_on=True))
        # Planlagt, men ikke startet ennå selv om klokka er over: fortsatt på.
        self.assertTrue(self.d([ring(1, "19:00")], "19:20", radio_on=True))

    def test_on_while_stream_runs_after_end(self):
        # Strømmen (og WSPR) går 30 min etter slutt. Ingen nedetid etter det.
        s = [ring(1, "19:00", "ended", ended="20:00")]
        self.assertTrue(self.d(s, "20:29", radio_on=True, last_needed="20:29"))
        self.assertFalse(self.d(s, "20:30", radio_on=True, last_needed="20:29"))
        # Uten kjent sluttid strømmes det ikke etterpå.
        self.assertFalse(self.d([ring(1, "19:00", "ended")], "20:05", radio_on=True, last_needed="20:00"))

    def test_extra_linger(self):
        s = [ring(1, "19:00", "ended", ended="20:00")]
        p = PowerPolicy(linger=timedelta(minutes=15))
        self.assertTrue(decide(s, at("20:40"), radio_on=True, last_needed=at("20:29"), policy=p).on)
        self.assertFalse(decide(s, at("20:45"), radio_on=True, last_needed=at("20:29"), policy=p).on)
        # Er den allerede av, skrus den ikke på igjen for nedetid.
        self.assertFalse(decide(s, at("20:40"), radio_on=False, last_needed=at("20:29"), policy=p).on)

    def test_no_flapping_between_close_rings(self):
        s = [ring(1, "19:00", "ended"), ring(2, "22:20")]
        # Neste oppvarming 21:15. Kl. 20:50 er det bare 25 min til, så den står på.
        self.assertTrue(self.d(s, "20:50", radio_on=True, last_needed="20:00"))
        # Kl. 20:15 er det 60 min til oppvarming. Det er nok til å skru av.
        self.assertFalse(self.d(s, "20:15", radio_on=True, last_needed="20:00"))

    def test_rings_outside_range_ignored(self):
        s = [ring(1, "19:00", "active", mhz=145.575)]
        self.assertFalse(self.d(s, "19:10", radio_on=True))
        self.assertFalse(self.d([ring(2, "19:00", mhz=145.575)], "18:55", radio_on=False))

    def test_custom_policy(self):
        p = PowerPolicy(warmup=timedelta(minutes=20))
        self.assertTrue(decide([ring(1, "19:00")], at("18:40"), radio_on=False, last_needed=None, policy=p).on)


class FakeRadio(Radio):
    """Radio med falske kommandoer: logger hva som kjøres og later som USB svarer."""

    def __init__(self, on=False, usb=True, **kw):
        self.cmds = []
        self.state = {"on": on}
        self.usb_present = usb
        super().__init__(run=self._run, usb_state=self._usb, sleep=lambda s: None, **kw)

    def _run(self, cmd):
        self.cmds.append(" ".join(cmd))
        if cmd[:2] == ["systemctl", "is-active"]:
            return 0 if self.state["on"] else 3
        if cmd[:2] == ["systemctl", "start"]:
            self.state["on"] = True
        if cmd[:2] == ["systemctl", "stop"]:
            self.state["on"] = False
        return 0

    def _usb(self):
        return ("running" if self.state["on"] else "bootloader") if self.usb_present else None


class ControllerTest(unittest.TestCase):
    def test_full_day(self):
        radio = FakeRadio(on=True)
        ctl = PowerController(radio=radio)
        sessions = [ring(1, "19:00")]
        ctl.update_plan(sessions, at("12:00"))
        # Agenten starter med radioen på uten noen ring: av.
        self.assertFalse(ctl.step(at("12:00")).on)
        self.assertFalse(radio.state["on"])
        self.assertIn("systemctl stop radiod@ringsdr-hf", radio.cmds)
        radio.cmds.clear()
        ctl.update_plan(sessions, at("18:50"))
        self.assertTrue(ctl.step(at("18:50")).on)
        self.assertEqual(radio.cmds[0], "systemctl start radiod@ringsdr-hf")
        ctl.update_plan([ring(1, "19:00", "active")], at("19:05"))
        ctl.step(at("19:05"))
        ctl.update_plan([ring(1, "19:00", "active")], at("20:00"))
        ctl.step(at("20:00"))
        ctl.update_plan([ring(1, "19:00", "ended", ended="20:01")], at("20:01"))
        self.assertTrue(ctl.step(at("20:30")).on)
        self.assertFalse(ctl.step(at("20:31")).on)
        self.assertFalse(radio.state["on"])

    def test_safe_without_plan_or_stale_plan(self):
        radio = FakeRadio(on=False)
        ctl = PowerController(radio=radio)
        self.assertTrue(ctl.step(at("03:00")).on)  # ingen plan ennå
        ctl.update_plan([], at("03:00"))
        ctl.step(at("03:00"))
        self.assertFalse(ctl.step(at("03:20")).on)
        self.assertTrue(ctl.step(at("05:30")).on)  # planen er over 2 timer gammel

    def test_hold_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            hold = Path(tmp) / "radio-on"
            radio = FakeRadio(on=False)
            ctl = PowerController(radio=radio, hold_file=hold)
            ctl.update_plan([], at("03:00"))
            self.assertFalse(ctl.step(at("03:00")).on)
            hold.touch()
            self.assertTrue(ctl.step(at("03:01")).on)
            self.assertTrue(radio.state["on"])

    def test_dry_run_changes_nothing(self):
        radio = FakeRadio(on=False)
        ctl = PowerController(radio=radio, dry_run=True)
        ctl.update_plan([ring(1, "19:00")], at("18:55"))
        self.assertEqual(ctl.step(at("18:55")), Decision(True, "lytter på Ring 1"))
        self.assertEqual(radio.cmds, ["systemctl is-active --quiet radiod@ringsdr-hf"])

    def test_missing_rx888_is_reported(self):
        radio = FakeRadio(on=False, usb=False)
        t = iter(range(0, 1000))
        radio.monotonic = lambda: next(t)
        with self.assertLogs("ringsdr.power", "WARNING"):
            self.assertFalse(radio.power_on())


class SysfsTest(unittest.TestCase):
    def test_rx888_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(rx888_state(root))
            dev = root / "1-1.2"
            dev.mkdir()
            (dev / "idVendor").write_text("04b4\n")
            (dev / "idProduct").write_text("00f3\n")
            self.assertEqual(rx888_state(root), "bootloader")
            (dev / "idProduct").write_text("00f1\n")
            self.assertEqual(rx888_state(root), "running")
            self.assertIsNone(rx888_state(root / "finnes-ikke"))


if __name__ == "__main__":
    unittest.main()
