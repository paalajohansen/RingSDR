import json
import os
import tempfile
import unittest
from pathlib import Path

from ringsdr import wspr
from ringsdr.wspr import SpotReader, WsprService, WsprnetError, WsprnetUploader, parse_all_wspr

# Slik wsprd skriver ALL_WSPR.TXT når jt-decoded gir den -f 14.096 (SSRC 14096).
LINE = "261216 1830 -21  0.31  14.0975123  LA1ABC JO59 37          0  0.52  1  0   0  0  22   123   456\n"
LINE2 = "261216 1832 -12 -0.40  14.0971000  <LA2XYZ> JO59ab 23     -1  0.80  1  0   2  1   0    55   900\n"
LINE3 = "261216 1832  -5  1.10  14.0970500  LA3QQ/P 30             0  0.70  1  0   0  0   0    10   999\n"


class ParseTest(unittest.TestCase):
    def test_type1_and_frequency_fix(self):
        s = parse_all_wspr(LINE, 14096)
        self.assertEqual((s.date, s.time, s.snr, s.message, s.drift, s.cycles, s.jitter),
                         ("261216", "1830", -21, "LA1ABC JO59 37", 0, 123, 0))
        # 14,096 MHz byttes med 14,0956 MHz: 400 Hz ned.
        self.assertAlmostEqual(s.freq_mhz, 14.0971123, places=7)

    def test_unknown_ssrc_is_left_alone(self):
        self.assertAlmostEqual(parse_all_wspr(LINE, 99999).freq_mhz, 14.0975123, places=7)

    def test_type2_and_type3(self):
        self.assertEqual(parse_all_wspr(LINE2).message, "<LA2XYZ> JO59ab 23")
        self.assertEqual(parse_all_wspr(LINE3).message, "LA3QQ/P 30")

    def test_garbage(self):
        for bad in ["", "<DecodeFinished>", "261216 1830 -21 0.3 14.0975 <...> JO59ab 23 0 0.5 1 0 0 0 0 1 1",
                    "foo bar baz"]:
            self.assertIsNone(parse_all_wspr(bad))

    def test_mept_line_matches_wsprd(self):
        s = parse_all_wspr(LINE, 14096)
        self.assertEqual(s.mept_line(),
                         "261216 1830   5 -21  0.3  14.097112  LA1ABC JO59 37          0   123    0")

    def test_ssrc_table(self):
        self.assertEqual(wspr.ssrc_for(14_095_600), 14096)
        self.assertEqual(len(wspr.DIAL_BY_SSRC), len(wspr.WSPR_DIAL_HZ))
        for f in wspr.WSPR_DIAL_HZ:
            self.assertTrue(1_000_000 <= f <= 30_000_000)

    def test_radiod_config_has_same_frequencies(self):
        conf = (Path(__file__).parents[2] / "config" / "radiod@ringsdr-hf.conf").read_text()
        section = conf.split("[WSPR]", 1)[1]
        line = next(l for l in section.splitlines() if l.strip().startswith("freq"))
        freqs = line.split("=", 1)[1].split("#")[0].strip().strip('"').split()

        def hz(s):
            mhz, rest = s.split("m")
            return int(mhz) * 1_000_000 + int(rest.ljust(6, "0"))
        self.assertEqual(sorted(hz(f) for f in freqs), sorted(wspr.WSPR_DIAL_HZ))


class ReaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "wspr"
        (self.dir / "14096").mkdir(parents=True)
        self.file = self.dir / "14096" / "ALL_WSPR.TXT"
        self.state = Path(self.tmp.name) / "state.json"

    def tearDown(self):
        self.tmp.cleanup()

    def append(self, text):
        with self.file.open("a") as fh:
            fh.write(text)

    def test_first_start_skips_old_lines(self):
        self.append(LINE)
        r = SpotReader(self.dir, self.state)
        self.assertEqual(r.read_new(), [])
        self.append(LINE2)
        self.assertEqual([s.time for s in r.read_new()], ["1832"])

    def test_commit_and_restart(self):
        self.file.touch()
        r = SpotReader(self.dir, self.state)
        r.read_new()
        self.append(LINE + LINE2)
        self.assertEqual(len(r.read_new()), 2)
        # Ikke levert: samme spotter neste gang, også etter omstart.
        self.assertEqual(len(SpotReader(self.dir, self.state).read_new()), 2)
        self.assertEqual(len(r.read_new()), 2)
        r.commit()
        self.assertEqual(SpotReader(self.dir, self.state).read_new(), [])
        self.assertIn(str(self.file), json.loads(self.state.read_text()))

    def test_partial_line_waits(self):
        self.file.touch()
        r = SpotReader(self.dir, self.state)
        r.read_new()
        self.append(LINE + LINE2[:20])
        self.assertEqual(len(r.read_new()), 1)
        r.commit()
        self.append(LINE2[20:])
        self.assertEqual([s.time for s in r.read_new()], ["1832"])

    def test_truncated_file_starts_over(self):
        self.file.touch()
        r = SpotReader(self.dir, self.state)
        r.read_new()
        self.append(LINE + LINE2)
        r.read_new()
        r.commit()
        self.file.write_text(LINE3)  # logrotate med copytruncate
        self.assertEqual([s.message for s in r.read_new()], ["LA3QQ/P 30"])

    def test_new_band_directory_is_read_from_start(self):
        r = SpotReader(self.dir, self.state)
        r.read_new()
        (self.dir / "7039").mkdir()
        (self.dir / "7039" / "ALL_WSPR.TXT").write_text(LINE.replace("14.0975123", " 7.0401000"))
        spots = r.read_new()
        self.assertEqual(len(spots), 1)
        self.assertAlmostEqual(spots[0].freq_mhz, 7.0401 - 7.039 + 7.0386, places=6)

    def test_from_start(self):
        self.append(LINE)
        self.assertEqual(len(SpotReader(self.dir, None, from_start=True).read_new()), 1)


class FakePost:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, url, body, ctype, timeout):
        self.calls.append((url, body, ctype))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


class UploadTest(unittest.TestCase):
    def test_multipart_fields(self):
        post = FakePost("1 out of 1 spot(s) added")
        up = WsprnetUploader("lb7pj", "JO59jwxx", post=post)
        self.assertEqual(up.upload([parse_all_wspr(LINE, 14096)]), (1, 1))
        url, body, ctype = post.calls[0]
        self.assertEqual(url, "http://wsprnet.org/meptspots.php")
        self.assertIn("boundary=", ctype)
        text = body.decode()
        for want in ('name="call"\r\n\r\nLB7PJ', 'name="grid"\r\n\r\nJO59jw\r\n', 'name="allmept"; filename=',
                     "LA1ABC JO59 37"):
            self.assertIn(want, text)

    def test_bad_identity(self):
        with self.assertRaises(ValueError):
            WsprnetUploader("LB7PJ", "Oslo")

    def test_unreadable_answer(self):
        up = WsprnetUploader("LB7PJ", "JO59", post=FakePost("<html>Error</html>"))
        with self.assertRaises(WsprnetError):
            up.upload([parse_all_wspr(LINE)])


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "14096").mkdir()
        self.file = self.dir / "14096" / "ALL_WSPR.TXT"
        self.file.touch()
        self.t = 0.0
        self.reader = SpotReader(self.dir, self.dir / "state.json")
        self.reader.read_new()

    def tearDown(self):
        self.tmp.cleanup()

    def svc(self, post):
        return WsprService(self.reader, WsprnetUploader("LB7PJ", "JO59", post=post), monotonic=lambda: self.t)

    def test_retry_after_error_then_success(self):
        post = FakePost(OSError("timeout"), "2 out of 2 spot(s) added")
        svc = self.svc(post)
        self.file.write_text(LINE + LINE2)
        self.assertEqual(svc.step(), 0)
        self.t = 60
        svc.step()
        self.assertEqual(len(post.calls), 1)  # venter fortsatt
        self.t = 121
        self.assertEqual(svc.step(), 2)
        self.t = 200
        self.assertEqual(svc.step(), 0)
        self.assertEqual(len(post.calls), 2)  # ingenting nytt å sende

    def test_partial_read_is_retried(self):
        post = FakePost("Upload limit reached. 1 out of 1 spot(s) added", "1 out of 2 spot(s) added")
        svc = self.svc(post)
        self.file.write_text(LINE + LINE2)
        svc.step()
        self.t = 121
        svc.step()
        self.assertEqual(len(post.calls), 2)
        self.assertEqual(post.calls[1][1].count(b"LA1ABC"), 1)


if __name__ == "__main__":
    unittest.main()
