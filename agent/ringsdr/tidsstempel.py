"""Sender lyden fra én mottaker til Icecast, med tidskode og SNR i MP3-en.

Brukes av ``scripts/ring-til-icecast.sh`` når mottakeren har et kallesignal
(``RINGSDR_MOTTAKER``). Den står mellom ``pcmrecord`` og Icecast og starter
koderen (ffmpeg) selv::

    pcmrecord ... | python3 -m ringsdr.tidsstempel 3686-lb7pj.mp3 12000 ffmpeg ... -f mp3 pipe:1

1. Lyden fra pcmrecord går videre til ffmpeg. Underveis noteres når hver bit
   kom ut av radiod (NTP-klokka), og SNR regnes ut av lyden før filteret.
2. MP3-en fra ffmpeg deles i rammer. Hver 64. ramme starter en blokk med
   tidspunktet og SNR, én bit per ramme (``ringsdr.tidskode``).
3. Rammene sendes til Icecast som en vanlig kilde (HTTP PUT), med
   ``ICECAST_URL``, ``ICECAST_PASSORD``, ``ICECAST_TLS`` og ``RINGSDR_NAVN``.

Brytes forbindelsen, avslutter vi, og agenten starter skriptet igjen.
Se docs/mikser.md.
"""

from __future__ import annotations

import base64
import logging
import math
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from array import array
from collections import deque
from typing import Optional

from . import tidskode

log = logging.getLogger("ringsdr.tidsstempel")

FRAME_S = 0.05  # SNR regnes per 50 ms
NOISE_WINDOW_S = 10.0  # støygulvet: 10. persentil over 10 s
SIGNAL_WINDOW_S = 1.5  # signalet: 90. persentil over 1,5 s
EPOCH_WINDOW_S = 30  # tidsankeret: minste verdi over 30 s


class SnrEstimator:
    """SNR fra lyden alene: de sterke rammene nå mot de svakeste de siste 10 s.

    Ingen tale gir rundt 0–5 dB. Godt signal gir 20–40 dB.
    """

    def __init__(self, rate: int):
        self.frame = max(1, int(rate * FRAME_S))
        self._acc = 0.0
        self._n = 0
        self.energies: deque = deque(maxlen=int(NOISE_WINDOW_S / FRAME_S))
        self._signal_frames = int(SIGNAL_WINDOW_S / FRAME_S)

    def feed(self, samples) -> None:
        acc, n, frame = self._acc, self._n, self.frame
        for s in samples:
            acc += s * s
            n += 1
            if n == frame:
                self.energies.append(acc / n + 1.0)
                acc = 0.0
                n = 0
        self._acc, self._n = acc, n

    def snr_db(self) -> Optional[float]:
        energies = list(self.energies)
        if len(energies) < self._signal_frames:
            return None
        all_e = sorted(energies)
        noise = all_e[len(all_e) // 10]
        recent = sorted(energies[-self._signal_frames:])
        signal = recent[(len(recent) * 9) // 10]
        return round(10 * math.log10(signal / noise), 1)


class Clock:
    """Når kom sample nr. n ut av radiod?

    Hver bit med lyd får ankomsttida si. Pakker kan bli forsinket, men aldri
    komme for tidlig, så den minste verdien av ``ankomst - n/rate`` over de
    siste sekundene er det beste anslaget for når sample 0 kom.
    """

    def __init__(self, rate: int, now=time.time):
        self.rate = rate
        self.samples = 0
        self._now = now
        self._mins: deque = deque()  # (sekund, minste epoke)

    def add(self, n: int) -> None:
        self.samples += n
        t = self._now()
        epoch = t - self.samples / self.rate
        sec = int(t)
        if self._mins and self._mins[-1][0] == sec:
            if epoch < self._mins[-1][1]:
                self._mins[-1] = (sec, epoch)
        else:
            self._mins.append((sec, epoch))
        while self._mins and self._mins[0][0] < sec - EPOCH_WINDOW_S:
            self._mins.popleft()

    def time_of(self, sample: float) -> Optional[float]:
        if not self._mins:
            return None
        return min(e for _, e in self._mins) + sample / self.rate


class Marker:
    """Setter tidskoden i rammene, én bit per ramme."""

    def __init__(self, clock: Clock, snr: SnrEstimator, lock: threading.Lock):
        self.clock, self.snr, self.lock = clock, snr, lock
        self.frames = 0
        self.out_samples = 0  # samples ut av koderen før denne rammen
        self.bits: list = [0] * tidskode.BLOCK_FRAMES

    def mark(self, frame: bytearray, info: tidskode.FrameInfo) -> None:
        k = self.frames % tidskode.BLOCK_FRAMES
        if k == 0:
            # Første sample i rammen, regnet om til samplingsraten inn.
            with self.lock:
                t = self.clock.time_of(self.out_samples * self.clock.rate / info.sample_rate)
            s = self.snr.snr_db()
            self.bits = (tidskode.encode_block(t, s) if t is not None
                         else [0] * tidskode.BLOCK_FRAMES)
        tidskode.set_bit(frame, self.bits[k])
        self.frames += 1
        self.out_samples += info.samples


def open_source(server: str, tls: bool, password: str, mount: str, name: str) -> socket.socket:
    """Kobler til Icecast som kilde (HTTP PUT, slik ffmpeg gjør)."""
    host, _, port = server.rpartition(":")
    if not host:
        host, port = server, ("443" if tls else "8000")
    sock = socket.create_connection((host, int(port)), timeout=10)
    if tls:
        sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
    auth = base64.b64encode(f"source:{password}".encode()).decode()
    name = " ".join(name.split())
    head = (f"PUT /{mount.lstrip('/')} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Authorization: Basic {auth}\r\n"
            "User-Agent: RingSDR\r\n"
            "Content-Type: audio/mpeg\r\n"
            f"Ice-Name: {name}\r\n"
            "Ice-Public: 0\r\n"
            "Expect: 100-continue\r\n\r\n")
    sock.sendall(head.encode("utf-8"))
    reply = b""
    while b"\r\n\r\n" not in reply and len(reply) < 8192:
        chunk = sock.recv(1024)
        if not chunk:
            break
        reply += chunk
    status = reply.split(b"\r\n", 1)[0].decode("latin-1", "replace")
    parts = status.split()
    if len(parts) < 2 or parts[1] not in ("100", "200"):
        sock.close()
        raise OSError(f"Icecast svarte: {status or 'ingenting'}")
    sock.settimeout(30)
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    return sock


def _pcm_loop(src, enc_stdin, clock: Clock, snr: SnrEstimator, lock: threading.Lock) -> None:
    rest = b""
    try:
        while True:
            chunk = src.read(4096)
            if not chunk:
                break
            enc_stdin.write(chunk)
            enc_stdin.flush()
            data = rest + chunk
            whole = len(data) // 2 * 2
            rest = data[whole:]
            samples = array("h", data[:whole])
            if sys.byteorder == "big":
                samples.byteswap()
            with lock:
                clock.add(len(samples))
            snr.feed(samples)
    except OSError:
        pass
    finally:
        try:
            enc_stdin.close()
        except OSError:
            pass


def run(mount: str, rate: int, encoder: list) -> int:
    password = os.environ.get("ICECAST_PASSORD")
    if not password:
        log.error("sett ICECAST_PASSORD")
        return 2
    clock = Clock(rate)
    snr = SnrEstimator(rate)
    lock = threading.Lock()
    sock = open_source(os.environ.get("ICECAST_URL", "ringqso.no:8000"),
                       os.environ.get("ICECAST_TLS", "0") == "1", password, mount,
                       os.environ.get("RINGSDR_NAVN", f"RingSDR {mount}"))
    log.info("sender %s med tidskode", mount)
    enc = subprocess.Popen(encoder, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    threading.Thread(target=_pcm_loop, args=(sys.stdin.buffer.raw, enc.stdin, clock, snr, lock),
                     daemon=True).start()
    marker = Marker(clock, snr, lock)
    splitter = tidskode.FrameSplitter()
    fd = enc.stdout.fileno()
    try:
        while True:
            data = os.read(fd, 4096)
            if not data:
                break
            out = bytearray()
            for frame, info in splitter.feed(data):
                marker.mark(frame, info)
                out += frame
            if out:
                sock.sendall(out)
    except OSError as e:
        log.warning("forbindelsen til Icecast brøt: %s", e)
        return 1
    finally:
        enc.kill()
        sock.close()
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 3:
        print("bruk: python3 -m ringsdr.tidsstempel <mountpoint> <samplingsrate> <koder ...>",
              file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="tidsstempel: %(message)s")
    try:
        return run(argv[0], int(argv[1]), argv[2:])
    except KeyboardInterrupt:
        return 0
    except OSError as e:
        log.error("%s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
