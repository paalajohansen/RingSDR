import math
import random
import unittest
from array import array

from ringsdr import tidskode
from ringsdr.mikser import (BLOCK, RATE, Selector, Timeline, build_status, call_from_tag,
                            group_inputs, mix)
from ringsdr.streams import mount_name
from ringsdr.tidsstempel import Clock, Marker, SnrEstimator


def fake_frame(bit=0, padding=0):
    # MPEG-2 Layer III, 64 kbit/s, 24 kHz: 192 byte (+1 med padding)
    h = bytearray([0xFF, 0xF3, 0x84 | (padding << 1) | bit, 0xC4])
    return h + bytes(72000 * 64 // 24000 + padding - 4)


class TidskodeTest(unittest.TestCase):
    def test_frame_info(self):
        info = tidskode.frame_info(fake_frame())
        self.assertEqual((info.length, info.sample_rate, info.samples), (192, 24000, 576))
        self.assertIsNone(tidskode.frame_info(b"ID3\x04"))

    def test_block_roundtrip(self):
        t = 1797532643.123
        bits = tidskode.encode_block(t, 17.5)
        self.assertEqual(len(bits), 64)
        ms, snr = tidskode.decode_block(bits)
        self.assertEqual(tidskode.unwrap_ms(ms, t + 30), t)
        self.assertEqual(snr, 17.5)
        self.assertIsNone(tidskode.decode_block(bits[:-1] + [1 - bits[-1]]))
        self.assertIsNone(tidskode.decode_block(tidskode.encode_block(t, None))[1])

    def test_splitter_skips_junk_and_handles_pieces(self):
        stream = b"ID3\x04\x00\x00\x00\x00\x00\x05\xff\xf3junk" + b"".join(
            fake_frame(i % 2, padding=i % 3 == 0) for i in range(10))
        sp = tidskode.FrameSplitter()
        frames = []
        for i in range(0, len(stream), 37):
            frames += [f for f, _ in sp.feed(stream[i:i + 37])]
        self.assertEqual([tidskode.get_bit(f) for f in frames], [i % 2 for i in range(10)])

    def test_marker_and_reader_agree(self):
        now = [1797532643.0]
        clock = Clock(12000, now=lambda: now[0])
        clock.add(12000)  # 1 s med lyd kom akkurat nå: sample 0 kom 1 s før
        marker = Marker(clock, SnrEstimator(12000), __import__("threading").Lock())
        reader = tidskode.BlockReader()
        hits = []
        for k in range(64 * 3 + 20):
            f = fake_frame()
            info = tidskode.frame_info(f)
            marker.mark(f, info)
            hit = reader.push(tidskode.get_bit(f))
            if hit:
                hits.append(hit)
        self.assertEqual([h[0] for h in hits], [0, 64, 128])
        # ramme 64 starter ved sample 64*576 av 24 kHz = 1,536 s etter sample 0
        self.assertAlmostEqual(tidskode.unwrap_ms(hits[1][1], now[0]), now[0] - 1 + 1.536, places=3)


class SnrTest(unittest.TestCase):
    def test_speech_vs_noise(self):
        rnd = random.Random(1)
        clean, noisy = SnrEstimator(12000), SnrEstimator(12000)
        for n in range(12000 * 6):
            talking = (n // 2400) % 2 == 0
            sig = 8000 * math.sin(n * 0.3) if talking else 0.0
            clean.feed([int(sig + rnd.gauss(0, 100))])
            noisy.feed([int(sig + rnd.gauss(0, 4000))])
        self.assertGreater(clean.snr_db(), 30)
        self.assertLess(noisy.snr_db(), 10)


class SelectorTest(unittest.TestCase):
    def test_picks_best_then_holds(self):
        s = Selector(hold_blocks=3, fade_blocks=2)
        self.assertEqual(s.step({"A": 10.0, "B": 20.0}), [("B", 0.0, 1.0)])
        # A blir bare litt bedre: ingen bytte (hysterese)
        for _ in range(10):
            self.assertEqual(s.step({"A": 22.0, "B": 20.0}), [("B", 1.0, 1.0)])

    def test_switch_with_crossfade(self):
        s = Selector(hold_blocks=3, fade_blocks=2)
        s.step({"A": 20.0, "B": 10.0})
        snr = {"A": 10.0, "B": 20.0}
        self.assertEqual(s.step(snr), [("A", 1.0, 1.0)])
        self.assertEqual(s.step(snr), [("A", 1.0, 1.0)])
        first = s.step(snr)  # tredje blokk: bytter
        self.assertEqual([p[0] for p in first], ["B", "A"])
        self.assertAlmostEqual(first[0][1], 0.0)
        self.assertAlmostEqual(first[1][1], 1.0)
        second = s.step(snr)
        self.assertAlmostEqual(second[0][2], 1.0)
        self.assertAlmostEqual(second[1][2], 0.0, places=6)
        self.assertEqual(s.step(snr), [("B", 1.0, 1.0)])

    def test_lost_receiver(self):
        s = Selector()
        s.step({"A": 20.0, "B": 10.0})
        self.assertEqual(s.step({"B": 10.0}), [("B", 0.0, 1.0)])
        self.assertEqual(s.step({}), [])

    def test_mix(self):
        a = array("h", [1000] * BLOCK)
        b = array("h", [-1000] * BLOCK)
        self.assertEqual(mix([(a, 1.0, 1.0)]), a)
        out = mix([(a, 1.0, 0.0), (b, 0.0, 1.0)])
        self.assertEqual(out[0], 1000)
        self.assertLess(out[-1], -990)


class TimelineTest(unittest.TestCase):
    def test_read_by_time(self):
        tl = Timeline()
        tl.add_pcm(array("h", range(RATE * 2 // 10)))  # 0,2 s med stigende verdier
        tl.add_pcm(array("h", [0] * RATE))
        tl.add_mark(2400, 1000.1, 12.0)  # sample 2400 ble tatt opp ved 1000,1
        self.assertAlmostEqual(tl.epoch(), 1000.0)
        self.assertTrue(tl.has(1000.05))
        self.assertEqual(tl.read(1000.05)[0], 1200)
        self.assertEqual(tl.read(1000.07)[0], 1680)  # leser videre uten hopp
        self.assertFalse(tl.has(1002.0))
        self.assertEqual(tl.snr_at(1000.2), 12.0)
        self.assertIsNone(tl.snr_at(999.0))


class NamesTest(unittest.TestCase):
    def test_mounts(self):
        self.assertEqual(mount_name(3_686_000, "LB7PJ"), "3686-lb7pj.mp3")
        self.assertEqual(mount_name(3_686_500, "LA1ABC/P"), "3686.5-la1abc_p.mp3")
        self.assertEqual(call_from_tag("la1abc_p"), "LA1ABC/P")
        self.assertEqual(group_inputs(["3686.mp3", "3686-lb7pj.mp3", "3686-la1abc.mp3",
                                       "7088.5-lb7pj.mp3", "lytt.html"]),
                         {"3686": ["3686-la1abc.mp3", "3686-lb7pj.mp3"],
                          "7088.5": ["7088.5-lb7pj.mp3"]})


class StatusTest(unittest.TestCase):
    def test_mixed_and_plain(self):
        class Fake:
            def status(self, sources):
                return {"freq_khz": "3686", "mount": "3686.mp3", "receivers": []}
        sources = {"3686.mp3": {}, "3686-lb7pj.mp3": {}, "7088.mp3": {"listeners": 3}}
        st = build_status({"3686": Fake()}, sources, 1.5)
        self.assertEqual(st["delay_s"], 1.5)
        self.assertEqual([r["mount"] for r in st["rings"]], ["3686.mp3", "7088.mp3"])
        self.assertEqual(st["rings"][1]["mixed"], False)
        self.assertEqual(st["rings"][1]["listeners"], 3)


if __name__ == "__main__":
    unittest.main()
