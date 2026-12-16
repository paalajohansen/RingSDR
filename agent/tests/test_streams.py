import unittest
from datetime import datetime, timezone

from ringsdr.plan import parse_session
from ringsdr.streams import StreamManager, mount_name, wanted_streams

UTC = timezone.utc


def ring(ring_id, hhmm, status="planned", mhz=3.686, name=None, mode="SSB"):
    return parse_session({
        "id": ring_id, "name": name or f"Ring {ring_id}", "date": "2026-11-29", "start_time": hhmm,
        "start": f"2026-11-29T{hhmm}:00+00:00", "freq_mhz": mhz, "mode": mode, "status": status,
    })


def at(hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 11, 29, h, m, tzinfo=UTC)


class FakeProc:
    def __init__(self, spec):
        self.spec = spec
        self.code = None

    def poll(self):
        return self.code


class MountNameTest(unittest.TestCase):
    def test_khz(self):
        self.assertEqual(mount_name(3_686_000), "3686.mp3")
        self.assertEqual(mount_name(14_285_000), "14285.mp3")
        self.assertEqual(mount_name(3_686_500), "3686.5.mp3")
        self.assertEqual(mount_name(28_385_250), "28385.25.mp3")
        self.assertEqual(mount_name(7_088_001), "7088.001.mp3")


class WantedTest(unittest.TestCase):
    def test_fifteen_minutes_before(self):
        self.assertEqual(wanted_streams([ring(1, "19:00")], at("18:44")), {})
        w = wanted_streams([ring(1, "19:00", name="Vestlandsringen")], at("18:45"))
        self.assertEqual(list(w), ["3686.mp3"])
        self.assertEqual(w["3686.mp3"].mode, "lsb")
        self.assertEqual(w["3686.mp3"].ssrc, 3_686_000)
        self.assertEqual(w["3686.mp3"].title, "Vestlandsringen")

    def test_ended_and_out_of_range(self):
        self.assertEqual(wanted_streams([ring(1, "19:00", status="ended")], at("19:10")), {})
        self.assertEqual(wanted_streams([ring(2, "19:00", mhz=145.5, mode="FM")], at("19:10")), {})

    def test_same_frequency_shares_stream(self):
        w = wanted_streams([ring(1, "19:00", status="active", name="A"),
                            ring(2, "19:30", name="B")], at("19:26"))
        self.assertEqual(list(w), ["3686.mp3"])
        self.assertEqual(w["3686.mp3"].title, "A / B")


class ManagerTest(unittest.TestCase):
    def setUp(self):
        self.t = 0.0
        self.started, self.stopped = [], []

        def launch(spec):
            p = FakeProc(spec)
            self.started.append(p)
            return p

        self.m = StreamManager(launch, self.stopped.append, clock=lambda: self.t)

    def test_start_and_stop(self):
        sessions = [ring(1, "19:00"), ring(2, "19:00", mhz=7.088)]
        self.m.step(sessions, at("18:56"))
        self.assertEqual(sorted(p.spec.mount for p in self.started), ["3686.mp3", "7088.mp3"])
        self.m.step(sessions, at("18:57"))
        self.assertEqual(len(self.started), 2)
        sessions = [ring(1, "19:00", status="ended"), ring(2, "19:00", status="active", mhz=7.088)]
        self.m.step(sessions, at("19:30"))
        self.assertEqual([p.spec.mount for p in self.stopped], ["3686.mp3"])
        self.assertEqual(list(self.m.running), ["7088.mp3"])
        self.m.stop_all()
        self.assertEqual(len(self.stopped), 2)

    def test_restart_with_backoff(self):
        sessions = [ring(1, "19:00", status="active")]
        self.m.step(sessions, at("19:00"))
        self.started[0].code = 1
        self.t = 1
        self.m.step(sessions, at("19:00"))  # ser at den døde, venter 5 s
        self.assertEqual(len(self.started), 1)
        self.t = 6
        self.m.step(sessions, at("19:00"))
        self.assertEqual(len(self.started), 2)
        self.started[1].code = 1
        self.t = 7
        self.m.step(sessions, at("19:00"))  # døde raskt igjen: venter 10 s
        self.t = 16
        self.m.step(sessions, at("19:00"))
        self.assertEqual(len(self.started), 2)
        self.t = 17
        self.m.step(sessions, at("19:00"))
        self.assertEqual(len(self.started), 3)

    def test_dry_run_starts_nothing(self):
        self.m.dry_run = True
        self.m.step([ring(1, "19:00", status="active")], at("19:00"))
        self.assertEqual(self.started, [])
        self.assertIn("3686.mp3", self.m.running)


if __name__ == "__main__":
    unittest.main()
