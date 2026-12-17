"""Tidskode i MP3-rammene: 1 bit per ramme i «private»-biten i rammehodet.

Mottakeren (``ringsdr.tidsstempel``) setter biten, mikseren
(``ringsdr.mikser``) leser den. Avspillere bryr seg ikke om biten, så
lytterne merker ingenting, og lyden blir ikke større. Fordi tidskoden ligger
i selve lyden, kommer den fram med nøyaktig samme forsinkelse som lyden,
uansett hvor treg eller ujevn nettforbindelsen er.

Én blokk er 64 rammer (1,5 s ved 24 kHz), med de mest betydende bitene først:

    8 bit  synk 0xA7
   40 bit  ms siden 1970 (mod 2^40), når første sample i første ramme ble tatt opp
    8 bit  SNR i halve dB (255 = ukjent)
    8 bit  CRC-8 av de 48 bitene med tid og SNR

Blokkene starter på hver 64. ramme fra mottakeren begynte å sende.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Optional

BLOCK_FRAMES = 64
SYNC = 0xA7
MS_MOD = 1 << 40

_BITRATES = {
    1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],  # MPEG-1 L3
    2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],  # MPEG-2/2.5 L3
}
_RATES = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}


@dataclass(frozen=True)
class FrameInfo:
    length: int
    sample_rate: int
    samples: int  # samples per ramme


def frame_info(h: bytes) -> Optional[FrameInfo]:
    """Leser et MP3-rammehode (4 byte). None hvis det ikke er Layer III."""
    if len(h) < 4 or h[0] != 0xFF or (h[1] & 0xE0) != 0xE0:
        return None
    ver = (h[1] >> 3) & 3
    layer = (h[1] >> 1) & 3
    bri = h[2] >> 4
    sri = (h[2] >> 2) & 3
    if ver == 1 or layer != 1 or bri in (0, 15) or sri == 3:
        return None
    rate = _RATES[ver][sri]
    kbps = _BITRATES[1 if ver == 3 else 2][bri]
    if ver == 3:
        return FrameInfo(144000 * kbps // rate + ((h[2] >> 1) & 1), rate, 1152)
    return FrameInfo(72000 * kbps // rate + ((h[2] >> 1) & 1), rate, 576)


class FrameSplitter:
    """Deler en MP3-strøm i hele rammer. Hopper over ID3 og annet rusk."""

    def __init__(self):
        self.buf = bytearray()
        self.synced = False

    def feed(self, data: bytes) -> Iterator[tuple[bytearray, FrameInfo]]:
        self.buf += data
        buf = self.buf
        i = 0
        while True:
            if len(buf) - i < 4:
                break
            info = frame_info(buf[i:i + 4])
            if info is None:
                self.synced = False
                i += 1
                continue
            end = i + info.length
            if not self.synced:
                # Første ramme etter et hopp: krev at neste ramme også ser riktig ut.
                if len(buf) < end + 4:
                    break
                nxt = frame_info(buf[end:end + 4])
                if nxt is None or nxt.sample_rate != info.sample_rate:
                    i += 1
                    continue
            if len(buf) < end:
                break
            self.synced = True
            yield bytearray(buf[i:end]), info
            i = end
        del buf[:i]


def get_bit(frame: bytes) -> int:
    return frame[2] & 1


def set_bit(frame: bytearray, bit: int) -> None:
    frame[2] = (frame[2] & 0xFE) | (bit & 1)


def crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def snr_code(snr: Optional[float]) -> int:
    if snr is None:
        return 255
    return max(0, min(254, round(snr * 2)))


def encode_block(t: float, snr: Optional[float]) -> list[int]:
    """64 biter for en blokk som starter ved tida t (sekunder)."""
    ms = int(round(t * 1000)) % MS_MOD
    payload = ms.to_bytes(5, "big") + bytes([snr_code(snr)])
    word = bytes([SYNC]) + payload + bytes([crc8(payload)])
    return [(byte >> (7 - k)) & 1 for byte in word for k in range(8)]


def decode_block(bits) -> Optional[tuple[int, Optional[float]]]:
    """(ms mod 2^40, snr) hvis de 64 bitene er en gyldig blokk."""
    if len(bits) != 64:
        return None
    word = bytes(int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, 64, 8))
    if word[0] != SYNC or crc8(word[1:7]) != word[7]:
        return None
    ms = int.from_bytes(word[1:6], "big")
    return ms, (None if word[6] == 255 else word[6] / 2)


def unwrap_ms(ms: int, near: float) -> float:
    """ms mod 2^40 → sekunder siden 1970, nærmest tida ``near``."""
    base = int(near * 1000)
    k = round((base - ms) / MS_MOD)
    return (ms + k * MS_MOD) / 1000


class BlockReader:
    """Finner blokkene i en strøm av biter, én bit per ramme.

    Leter på alle posisjoner. En tilfeldig treff (synk og CRC stemmer ved en
    feil) skjer omtrent én gang i halvtimen. Mikseren bruker medianen av
    mange blokker, så et slikt treff gjør ingen skade.
    """

    def __init__(self):
        self.bits: list[int] = []
        self.frames = 0  # rammer sett

    def push(self, bit: int) -> Optional[tuple[int, int, Optional[float]]]:
        """Gir (rammenummer der blokka startet, ms, snr) når en blokk er ferdig."""
        self.bits.append(bit)
        if len(self.bits) > BLOCK_FRAMES:
            del self.bits[0]
        self.frames += 1
        if len(self.bits) < BLOCK_FRAMES:
            return None
        hit = decode_block(self.bits)
        if hit is None:
            return None
        return self.frames - BLOCK_FRAMES, hit[0], hit[1]
