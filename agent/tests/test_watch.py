import unittest
from datetime import datetime, timedelta, timezone

from ringsdr.plan import parse_session
from ringsdr.streams import StreamManager
from ringsdr.watch import RingWatcher, merge_active


def item(ring_id, status="planned"):
    return {"id": ring_id, "name": f"Ring {ring_id}", "date": "2026-11-29", "start_time": "19:00",
            "start": "2026-11-29T19:00:00+00:00", "freq_mhz": 3.65, "mode": "SSB", "status": status}


class FakeClient:
    def __init__(self):
        self.today_items = [item(1), item(2)]
        self.active_items = []
        self.calls = []

    def today(self):
        self.calls.append("today")
        return self.today_items

    def active(self):
        self.calls.append("active")
        return self.active_items


class WatcherTest(unittest.TestCase):
    def test_today_every_ten_minutes_active_every_minute(self):
        t = [0.0]
        client = FakeClient()
        w = RingWatcher(client, clock=lambda: t[0])
        for _ in range(21):  # 21 runder, én i minuttet
            w.poll()
            t[0] += 60
        self.assertEqual(client.calls.count("today"), 3)  # minutt 0, 10 og 20
        self.assertEqual(client.calls.count("active"), 18)
        self.assertEqual(len(client.calls), 21)  # aldri mer enn én forespørsel per runde

    def test_status_from_active(self):
        t = [0.0]
        client = FakeClient()
        w = RingWatcher(client, clock=lambda: t[0])
        w.poll()
        t[0] += 60
        client.active_items = [{"ring": {"id": 1, "name": "Ring 1", "freq_mhz": 3.65, "mode": "SSB"},
                                "date": "2026-11-29", "status": "active"}]
        self.assertEqual([s.status for s in w.poll()], ["active", "planned"])
        t[0] += 60
        client.active_items = []
        self.assertEqual([s.status for s in w.poll()], ["ended", "planned"])

    def test_end_time_is_remembered(self):
        t = [0.0]
        wall = [datetime(2026, 11, 29, 19, 0, tzinfo=timezone.utc)]
        client = FakeClient()
        w = RingWatcher(client, clock=lambda: t[0], wall=lambda: wall[0])
        w.poll()

        def tick():
            t[0] += 60
            wall[0] += timedelta(minutes=1)
            return w.poll()

        client.active_items = [item(1, "active")]
        tick()
        client.active_items = []
        sessions = tick()  # 19:02: ringen er borte fra /active
        ended_at = datetime(2026, 11, 29, 19, 2, tzinfo=timezone.utc)
        self.assertEqual(sessions[0].ended_at, ended_at)
        # /today hentes på nytt og sier ended uten sluttid: vi husker vår.
        client.today_items = [item(1, "ended"), item(2)]
        while client.calls[-1] != "today" or len(client.calls) < 4:
            sessions = tick()
        self.assertEqual(sessions[0].ended_at, ended_at)
        self.assertTrue(sessions[0].should_listen(ended_at + timedelta(minutes=29)))
        self.assertFalse(sessions[0].should_listen(ended_at + timedelta(minutes=30)))

    def test_ring_never_seen_active_gets_no_end_time(self):
        client = FakeClient()
        client.today_items = [item(1, "ended")]
        w = RingWatcher(client)
        self.assertIsNone(w.poll()[0].ended_at)

    def test_frequency_change_while_active(self):
        t = [0.0]
        client = FakeClient()
        client.today_items = [{**item(1, "active"), "freq_mhz": 5.346}]
        w = RingWatcher(client, clock=lambda: t[0])
        now = datetime(2026, 11, 29, 19, 5, tzinfo=timezone.utc)
        started, stopped = [], []

        class Proc:
            def poll(self):
                return None

        def launch(spec):
            started.append((spec.mount, spec.ssrc, spec.mode))
            return Proc()

        m = StreamManager(launch, stopped.append)
        m.step(w.poll(), now)
        client.active_items = [{"ring": {"id": 1, "name": "Ring 1", "freq_mhz": 5.347, "mode": "SSB"},
                                "date": "2026-11-29", "status": "active"}]
        t[0] += 60
        m.step(w.poll(), now)  # neste minutt, lenge før neste /today
        self.assertEqual(client.calls, ["today", "active"])
        self.assertEqual(started, [("5346.mp3", 5_346_000, "usb"), ("5347.mp3", 5_347_000, "usb")])
        self.assertEqual(len(stopped), 1)
        self.assertEqual(list(m.running), ["5347.mp3"])
        # Ringen avsluttes: strømmen går videre på den nye frekvensen.
        client.active_items = []
        t[0] += 60
        self.assertEqual(w.poll()[0].freq_hz, 5_347_000)

    def test_active_without_frequency_keeps_ours(self):
        merged = merge_active([parse_session(item(1))], [parse_session({"id": 1, "status": "active"})])
        self.assertEqual((merged[0].freq_hz, merged[0].mode, merged[0].status), (3_650_000, "SSB", "active"))

    def test_active_ring_not_in_today_is_added(self):
        merged = merge_active([parse_session(item(1))], [parse_session(item(9, "active"))])
        self.assertEqual([(s.ring_id, s.status) for s in merged], [(1, "planned"), (9, "active")])


if __name__ == "__main__":
    unittest.main()
