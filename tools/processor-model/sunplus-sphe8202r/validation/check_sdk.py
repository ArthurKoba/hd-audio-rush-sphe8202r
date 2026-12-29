"""Compare Sunplus DSP3 raw DEFLATE images with the factory ROM slot table."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import struct
import zlib

from firmware_pm import profile, profile_at


def unpack(path):
    # Sunplus fgzip omits the gzip header but keeps the CRC32 and size trailer.
    dec = zlib.decompressobj(-15)
    try:
        data = dec.decompress(path.read_bytes(), 1 << 20)
    except zlib.error as exc:
        raise ValueError(f"{path}: invalid DEFLATE stream") from exc
    trailer = struct.pack("<II", zlib.crc32(data), len(data))
    if not data or not dec.eof or dec.unused_data != trailer:
        raise ValueError(f"{path}: invalid stream, CRC32 or size")
    return data


def positions(data, pattern):
    start = data.find(pattern)
    while start >= 0:
        if start % 3 == 0:
            yield start // 3
        start = data.find(pattern, start + 1)


def windows(data):
    for i in range(0, len(data) - 26, 3):
        part = data[i:i + 27]
        if len(set(part)) > 7:
            yield part


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dsp3", type=Path, help="directory with Sunplus *.bin.gz images")
    args = parser.parse_args()
    images = defaultdict(list)
    for path in sorted(args.dsp3.rglob("*.bin.gz")):
        images[unpack(path)].append(str(path.relative_to(args.dsp3)))
    if not images:
        parser.error("no *.bin.gz images found")
    print(f"SDK files={sum(map(len, images.values()))} distinct={len(images)}")

    slots = defaultdict(list)
    for slot in range(32):
        slots[profile(slot)].append(slot)
    # This descriptor is present in drv_other but has no entry in the ROM table.
    slots[profile_at(0x8079B9A0)].append("0x8079B9A0")
    owners = Counter(part for data in slots for part in set(windows(data)))
    specific = {k for k, count in owners.items() if count == 1}
    shared = set()
    for data in images:
        shared.update(part for part in windows(data) if part in owners)
    for data, indices in slots.items():
        matches = set(windows(data)) & shared
        print(f"profile={indices} shared={len(matches)} specific={len(matches & specific)}")

    common = profile(26)[0xB2A * 3:0xB8E * 3]
    if len(common) != 300:
        raise ValueError("short slot-26 image")
    for name, corpus in (("ROM", slots), ("SDK", images)):
        for pattern in (common, bytes.fromhex("5000A2"), bytes.fromhex("5001A2")):
            label = "slot-26[0B2A..0B8D]" if pattern == common else pattern.hex().upper()
            hits = 0
            for data, aliases in corpus.items():
                offsets = list(positions(data, pattern))
                if offsets:
                    hits += 1
                    if label == "5001A2":
                        print(name, aliases, "word offsets:", " ".join(f"{i:04X}" for i in offsets))
            print(f"{name} {label} images={hits}/{len(corpus)}")


if __name__ == "__main__":
    main()
