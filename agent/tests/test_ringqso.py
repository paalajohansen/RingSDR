import json
import threading
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ringsdr.cli import format_detail, format_sessions
from ringsdr.plan import parse_session, parse_sessions, radiod_mode
from ringsdr.ringqso import RingQSOClient, RingQSOError

TODAY = [
    {"id": 12, "name": "Søndagsringen", "date": "2026-11-29", "start_time": "19:00",
     "start": "2026-11-29T19:00:00+01:00", "freq_mhz": 3.65, "mode": "SSB", "status": "planned"},
    {"ring": {"id": 7, "name": "60-metersringen", "freq_mhz": 5.346, "mode": "SSB", "start_time": "09:00"},
     "date": "2026-11-29", "start": "2026-11-29T09:00:00+01:00", "status": "ended"},
]
SESSION_12 = {
    "ring": {"id": 12, "name": "Søndagsringen", "freq_mhz": 3.65, "mode": "SSB", "start_time": "19:00"},
    "date": "2026-11-29", "start": "2026-11-29T19:00:00+01:00", "status": "active",
    "started_at": "2026-11-29T17:58:03Z", "message": "Velkommen",
    "current": {"id": 345, "callsign": "LA1ABC", "name": "Ola", "qth": "Hamar"},
    "participants": [
        {"id": 345, "callsign": "LA1ABC", "name": "Ola", "qth": "Hamar", "position": 1, "qrt": False},
        {"id": 346, "callsign": "LB7PJ", "name": "Pål", "qth": "", "position": 2, "qrt": True},
    ],
}


class FakeRingQSO(BaseHTTPRequestHandler):
    log: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.log.append((self.path, self.headers.get("If-None-Match"), self.headers.get("Authorization")))
        routes = {"/api/v1.php/today": TODAY, "/api/v1.php?path=today": TODAY,
                  "/api/v1.php/rings/12/today": SESSION_12}
        if self.path not in routes:
            body = json.dumps({"error": "not_found", "message": "Fant ikke ringen."}).encode()
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        etag = '"v1"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.end_headers()
            return
        body = json.dumps(routes[self.path]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("ETag", etag)
        self.end_headers()
        self.wfile.write(body)


class ClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeRingQSO)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/api/v1.php"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        FakeRingQSO.log.clear()
        self.t = 1000.0
        self.slept = []
        self.client = RingQSOClient(self.base, clock=lambda: self.t, sleep=self._sleep)

    def _sleep(self, s):
        self.slept.append(s)
        self.t += s

    def test_etag_and_throttle(self):
        self.assertEqual(len(self.client.today()), 2)
        self.t += 59  # under ett minutt: ingen ny forespørsel
        self.client.today()
        self.assertEqual(self.client.requests_sent, 1)
        self.t += 1  # nå spør vi igjen, med ETag, og får 304
        self.assertEqual(self.client.today(), TODAY)
        self.assertEqual(self.client.requests_sent, 2)
        self.assertEqual(FakeRingQSO.log[-1][1], '"v1"')
        self.assertTrue(all(auth is None for _, _, auth in FakeRingQSO.log))

    def test_refuses_short_interval(self):
        with self.assertRaises(ValueError):
            RingQSOClient(self.base, min_interval=59)

    def test_one_request_per_minute_across_addresses(self):
        self.client.today()
        self.t += 10
        self.client.ring_session(12)  # ny adresse: venter resten av minuttet
        self.assertEqual(self.slept, [50])
        self.t += 30
        self.client.today()  # har svar fra før: ingen ny forespørsel og ingen venting
        self.assertEqual(self.client.requests_sent, 2)
        self.assertEqual(self.slept, [50])

    def test_path_param(self):
        c = RingQSOClient(self.base, use_path_param=True, clock=lambda: self.t)
        self.assertEqual(len(c.today()), 2)
        self.assertEqual(FakeRingQSO.log[-1][0], "/api/v1.php?path=today")

    def test_error_message(self):
        with self.assertRaises(RingQSOError) as cm:
            self.client.ring_session(99)
        self.assertEqual(cm.exception.status, 404)
        self.assertEqual(str(cm.exception), "Fant ikke ringen.")

    def test_ring_session(self):
        data = self.client.ring_session(12)
        text = format_detail(data)
        self.assertIn("Prater nå: LA1ABC Ola", text)
        self.assertIn("QRT", text)


class PlanTest(unittest.TestCase):
    def test_parse_flat_and_nested(self):
        a, b = parse_sessions(TODAY)
        self.assertEqual((a.ring_id, a.freq_hz, a.radiod_mode), (7, 5_346_000, "usb"))
        self.assertEqual((b.ring_id, b.freq_hz, b.radiod_mode), (12, 3_650_000, "lsb"))
        self.assertEqual(b.name, "Søndagsringen")

    def test_modes(self):
        self.assertEqual(radiod_mode("SSB", 14_200_000), "usb")
        self.assertEqual(radiod_mode("FM", 145_575_000), "fm")
        self.assertIsNone(radiod_mode("SSB", None))

    def test_should_listen(self):
        s = parse_session(TODAY[0])
        self.assertFalse(s.should_listen(datetime(2026, 11, 29, 16, 59, tzinfo=timezone.utc)))
        self.assertTrue(s.should_listen(datetime(2026, 11, 29, 17, 0, tzinfo=timezone.utc)))
        self.assertFalse(parse_session(TODAY[1]).should_listen(datetime(2026, 11, 29, 8, 30, tzinfo=timezone.utc)))
        self.assertTrue(parse_session(SESSION_12).should_listen(datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)))

    def test_never_started_ring_gives_up_after_one_hour(self):
        s = parse_session(TODAY[0])  # planlagt, starter 18:00 UTC
        self.assertTrue(s.should_listen(datetime(2026, 11, 29, 18, 59, tzinfo=timezone.utc)))
        self.assertFalse(s.should_listen(datetime(2026, 11, 29, 19, 0, tzinfo=timezone.utc)))
        # Startes den sent likevel, lytter vi.
        late = replace(s, status="active")
        self.assertTrue(late.should_listen(datetime(2026, 11, 29, 22, 0, tzinfo=timezone.utc)))

    def test_listens_30_minutes_after_end(self):
        ended = replace(parse_session(TODAY[0]), status="ended",
                        ended_at=datetime(2026, 11, 29, 19, 30, tzinfo=timezone.utc))
        self.assertTrue(ended.should_listen(datetime(2026, 11, 29, 19, 59, tzinfo=timezone.utc)))
        self.assertFalse(ended.should_listen(datetime(2026, 11, 29, 20, 0, tzinfo=timezone.utc)))
        # Uten kjent sluttid lytter vi ikke.
        self.assertFalse(replace(ended, ended_at=None).should_listen(
            datetime(2026, 11, 29, 19, 31, tzinfo=timezone.utc)))

    def test_ended_at_from_api(self):
        s = parse_session({**TODAY[1], "ended_at": "2026-11-29T10:05:00+01:00"})
        self.assertEqual(s.ended_at, datetime(2026, 11, 29, 9, 5, tzinfo=timezone.utc))

    def test_outside_receiver_range(self):
        now = datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc)
        base = {"id": 30, "name": "2 m-ringen", "date": "2026-11-29", "start_time": "18:00",
                "start": "2026-11-29T18:00:00+01:00", "mode": "FM", "status": "active"}
        vhf = parse_session({**base, "freq_mhz": 145.575})
        self.assertFalse(vhf.in_range)
        self.assertFalse(vhf.should_listen(now))
        mw = parse_session({**base, "freq_mhz": 0.9, "mode": "SSB"})
        self.assertFalse(mw.should_listen(now))
        for mhz in (1.0, 28.5, 30.0):
            self.assertTrue(parse_session({**base, "freq_mhz": mhz}).should_listen(now), mhz)
        text = format_sessions([vhf], now)
        self.assertIn("nei*", text)
        self.assertIn("Utenfor 1–30 MHz", text)

    def test_format(self):
        text = format_sessions(parse_sessions(TODAY), datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc))
        self.assertIn("3.650 MHz", text)
        self.assertIn("SSB (lsb)", text)
        self.assertIn("ja", text)
        self.assertEqual(format_sessions([], datetime.now(timezone.utc)), "Ingen ringer i dag.")


if __name__ == "__main__":
    unittest.main()
