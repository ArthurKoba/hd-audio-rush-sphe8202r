"""Bounded width experiment, not a general DSP emulator. Only slot-26, two samples per block."""

from pathlib import Path
import ctypes as ct
from hashlib import sha256
from struct import pack
from tempfile import TemporaryDirectory
from itertools import product
from collections import Counter

from firmware_pm import profile

data = profile(26)
if sha256(data).hexdigest() != "bef0886b29f7ab49189f8e71f15d26068014a2f700782da1254e2b42ecbd1ca5":
    raise ValueError("unexpected slot-26")
pm = [int.from_bytes(data[i : i + 3], "big") for i in range(0, len(data), 3)]


def signed(x, bits):
    sign = 1 << (bits - 1)
    return ((x + sign) & (2 * sign - 1)) - sign


def init_tables():
    # Normal return from 0B27 via 0CAC, followed by 0412. No asynchronous writes.
    for pc, op in [
        (0x24, 0x1C300F),
        (0x300, 0x183AEF),
        (0x411, 0x1CB27F),
        (0xB28, 0x380008),
        (0x412, 0x380015),
        (0x419, 0xA000F),
        (0x36, 0x1D500F),
        (0x1500, 0x19991F),
    ]:
        if pm[pc] != op:
            raise ValueError(hex(pc))
    table = {}
    for w in pm[0x1991:0x19CA]:
        if w & 0xFC000F == 0x380000:
            address = (w >> 4) & 0x3FFF
        elif w & 0xF0000F == 0x40000A:
            ar = signed(w >> 4, 16)
        elif w == 0x5800A1:
            table[address] = ar
            address += 1
        else:
            raise ValueError(hex(w))
    # Microsoft ADPCM constants. Compare with libsndfile src/ms_adpcm.c lines 42-57.
    expected = [230, 230, 230, 230, 307, 409, 512, 614, 768, 614, 512, 409, 307, 230, 230, 230]
    coef = [256, 512, 0, 192, 240, 460, 392, 0, -256, 0, 64, 0, -208, -232]
    if table != dict(enumerate(expected)) | dict(enumerate(coef, 0x20)):
        raise ValueError("table mismatch")
    sites = [pc for pc, w in enumerate(pm) if w == 0x5001A2]
    if len(sites) != 20 or sites[-2:] != [0x1736, 0x1768]:
        raise ValueError("lookup inventory")
    for a, b in zip(sites[:18:2], sites[1:18:2]):
        if not (
            b == a + 4
            and pm[a - 3] == 0x40020A
            and pm[a - 2] in (0x804044, 0x804054, 0x804064)
            and pm[a - 1] == pm[b - 1] == 0x22620F
            and pm[b - 2] == 0x40027A
            and (pm[a + 1], pm[b + 1]) in [(0x9040BA, 0x9040DA), (0x9040CA, 0x9040EA)]
        ):
            raise ValueError(hex(a))
    return table


# Actual host decoder as independent reference. One mono MS ADPCM block per vector.
sf = ct.CDLL("libsndfile.so.1")
sf.sf_open.argtypes = [ct.c_char_p, ct.c_int, ct.c_void_p]
sf.sf_open.restype = ct.c_void_p
sf.sf_read_short.argtypes = [ct.c_void_p, ct.POINTER(ct.c_short), ct.c_int64]
sf.sf_read_short.restype = ct.c_int64
sf.sf_close.argtypes = [ct.c_void_p]
sf.sf_version_string.restype = ct.c_char_p


def reference(path, predictor, sample1, sample2, delta, nibble, next_nibble):
    # WAVEFORMATEX and seven coefficient pairs, 500 samples per block.
    fmt = pack("<HHIIHHHHH", 2, 1, 8000, 4096, 256, 4, 32, 500, 7)
    fmt += b"".join(pack("<hh", table[32 + i], table[39 + i]) for i in range(7))
    payload = pack("<BhhhB", predictor, delta, sample1, sample2, nibble * 16 + next_nibble) + bytes(
        248
    )
    chunks = b"WAVEfmt " + pack("<I", len(fmt)) + fmt + b"fact" + pack("<II", 4, 500)
    chunks += b"data" + pack("<I", len(payload)) + payload
    path.write_bytes(b"RIFF" + pack("<I", len(chunks)) + chunks)
    info = (ct.c_int64 * 4)()
    handle = sf.sf_open(bytes(path), 0x10, ct.byref(info))
    if not handle:
        raise ValueError("sf_open")
    try:
        samples = (ct.c_short * 4)()
        if sf.sf_read_short(handle, samples, 4) != 4 or list(samples[:2]) != [sample2, sample1]:
            raise ValueError("decoder/header")
        return tuple(samples[2:])
    finally:
        sf.sf_close(handle)


def run(bits, lane, predictor, sample1, sample2, delta, nibble, next_nibble, old_flags=False):
    # Register numbers follow the encoded DREG field. Only data effects of the
    # straight-line fragments are in scope. Omit I6/I7 pointer writeback.
    reg = [0] * 16
    wrap = lambda x: signed(x, bits)
    dm = {0x407 + lane: sample1, 0x409 + lane: sample2, 0x40F + lane: delta}
    # Actual coefficient and shift sequences for both channels. Supply predictor
    # bytes after header unpacking. Interleaved output stores have no DM feedback.
    lookup_start = [0x1617, 0x1621][lane]
    dm[0x406 if lane == 0 else 0x404] = predictor
    for w in pm[lookup_start : lookup_start + 9]:
        if w >> 20 == 4:
            reg[w & 15] = signed(w >> 4, 16)
        elif w >> 18 == 0x20:
            reg[w & 15] = dm[(w >> 4) & 0x3FFF]
        elif w == 0x22620F:
            reg[10] = wrap(reg[10] + reg[4])
        elif w == 0x5001A2:
            reg[10] = table[reg[10]]
        elif w >> 18 == 0x24:
            dm[(w >> 4) & 0x3FFF] = reg[w & 15]
        else:
            raise ValueError(hex(w))
    for w in pm[0x16BB:0x16DD]:
        if w >> 18 == 0x20:
            reg[w & 15] = dm.get((w >> 4) & 0x3FFF, 0)
        elif w == 0x0F3008:
            reg[14] = wrap(reg[8] << 8)
        elif w >> 18 == 0x24:
            dm[(w >> 4) & 0x3FFF] = reg[w & 15]
        elif w not in (0x7800E9, 0x7800ED):
            raise ValueError(hex(w))
    start, stop = [(0x1714, 0x173F), (0x1747, 0x1771)][lane]
    samples = []
    for symbol in (nibble, next_nibble):
        dm[0x411] = symbol
        for pc in range(start, stop):
            w = pm[pc]
            d = w & 15
            a = (w >> 4) & 0x3FFF
            if w >> 18 == 0x20:
                reg[d] = dm[a]
            elif w >> 18 == 0x24:
                dm[a] = reg[d]
            elif w >> 20 == 4:
                reg[d] = signed(w >> 4, 16)
            elif w >> 8 == 0x0D00:
                reg[(w >> 4) & 15] = reg[d]
            elif w in (0x20800F, 0x21090F, 0x20860F):
                if w == 0x21090F:
                    acc += reg[3] * reg[7]
                else:
                    acc = reg[2 if w == 0x20800F else 14] * reg[6]
                reg[12] = wrap(acc >> bits)
            elif w == 0x22E20F:
                reg[10] = wrap(reg[10] - reg[4])
            elif w == 0x22620F:
                reg[10] = wrap(reg[10] + reg[4])
            elif w == 0x2B82AA:
                test = reg[10] if old_flags else reg[10] & reg[4]
            elif w == 0x227801:
                if test:
                    reg[10] = reg[0]
            elif w in (0x0F3210, 0x0F3208, 0x0F3408):
                reg[14] = wrap(reg[12 if w == 0x0F3408 else 10] << (w & 255))
            elif w == 0x226C0F:
                reg[10] = wrap(reg[12] + reg[5])
            elif w in (0x2AE6AA, 0x2AEEAA, 0x2AE2AA):
                test = reg[10 if w == 0x2AE2AA else 14] - reg[5 if w == 0x2AEEAA else 4]
            elif w in (0x220002, 0x220804, 0x220004):
                if test > 0 if w == 0x220002 else test < 0:
                    reg[10] = reg[5 if w == 0x220804 else 4]
            elif w in (0x7800E9, 0x7800ED):
                samples.append(reg[14] >> 8)
            elif w == 0x7800EC:
                pass  # duplicate left output to I7 without advancing
            elif w == 0x5001A2:
                reg[10] = table[reg[10]]  # candidate logical value, no PX assumption
            else:
                raise ValueError(f"{pc:04X} {w:06X}")
    return tuple(samples)


if __name__ == "__main__":
    table = init_tables()
    print(sf.sf_version_string().decode(), "tables = 16 + 7 + 7, lookup sites = 18 + 2")
    counts = Counter()
    failures = {}
    total = 0
    with TemporaryDirectory() as temp:
        for pred, pair, delta, n, m in product(
            range(7),
            [(0, 0), (1000, -250), (-311, 785), (31000, 22000), (-31000, -22000)],
            (16, 87, 512),
            range(16),
            range(16),
        ):
            vector = (pred, *pair, delta, n, m)
            expected = reference(Path(temp) / "ref.wav", *vector)
            total += 1
            for bits, old in [(16, False), (23, False), (24, True), (24, False), (25, False)]:
                result = [run(bits, lane, *vector, old_flags=old) for lane in (0, 1)]
                key = (bits, "old" if old else "fixed")
                if result[0] == result[1] == expected:
                    counts[key] += 1
                else:
                    failures.setdefault(key, (vector, expected, result))
    for key in sorted(set(counts) | set(failures)):
        print(key, counts[key], "/", total, "first mismatch", failures.get(key))
    expected_counts = {
        (16, "fixed"): 33,
        (23, "fixed"): 33,
        (25, "fixed"): 33,
        (24, "old"): 10001,
        (24, "fixed"): 26880,
    }
    if total != 26880 or counts != expected_counts:
        raise SystemExit("inspect mismatches")
