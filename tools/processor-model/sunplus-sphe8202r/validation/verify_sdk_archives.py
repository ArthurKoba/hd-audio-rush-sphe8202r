"""Offline checks for the 8202R build inventory and the pinned 8202L reference."""

import argparse
from collections import Counter
import csv
from pathlib import Path
import re
import struct
import subprocess
import zlib

ROOT = Path(__file__).resolve().parents[4]
EVIDENCE = ROOT / "evidence"
REV = "78143e63d9b66b0ba1c5c83dd1cc13c2f173a010"


def check(ok, context):
    if not ok:
        raise ValueError(context)


def restored_files(note, sdk):
    pattern = r"^\| \[([^\]]+)\]\(8202R_071217/\1\) \| (\d+) \| ([\da-f]{8}) \| (8202L|Предпросмотр) \|$"
    files = re.findall(pattern, note, re.M)
    check(len({row[0] for row in files}) == len(files) == 7, "file inventory")
    for path, size, crc, source in files:
        check(not Path(path).is_absolute() and ".." not in Path(path).parts, path)
        data = (EVIDENCE / "8202R_071217" / path).read_bytes()
        normalized = b"".join(data.split()).replace(b"\\", b"")
        check(len(normalized) == int(size) and f"{zlib.crc32(normalized):08x}" == crc, path)
        check((path == "dsp3.bat") == (source == "Предпросмотр"), path)
        if sdk and source == "8202L":
            ref = subprocess.check_output(["git", "-C", sdk, "show", f"{REV}:{path}"])
            clean = b"\n".join(line.rstrip() for line in ref.splitlines())
            if path == "Makefile.sutl":
                clean = clean.replace(b"\t      \t", b"\t\t")
            check(data.rstrip(b"\n") == clean.rstrip(b"\n"), path)
    print("8202R: 7 normalized preview checks passed")


def inventory(sdk):
    note = (EVIDENCE / "8202R_071217.md").read_text(encoding="utf-8")
    restored_files(note, sdk)
    table = note.split("```csv\n", 1)[1].split("\n```", 1)[0]
    rows = list(csv.DictReader(table.splitlines()))
    origins = {}
    wrappers = {}
    for i, row in enumerate(rows, 1):
        source, target = row["input"], row["copy_to"]
        if i <= 60:
            check(int(row["step"]) == i and target not in origins, row)
            if source not in origins:
                check(source.startswith(("8202R/dsp3.8202R", "8202D/dsp3.8202D.")), row)
            origins[target] = origins.get(source, source)
            check(row["original"] == origins[target], row)
            name = target + ".c"
        else:
            check(not row["step"] and not target and source.endswith(".bin"), row)
            check(row["original"] == source, row)
            name = source[:-4] + ".c"
        if row["wrapper"]:
            check(row["wrapper"] == name and name not in wrappers, row)
            wrappers[name] = row["library"]
        else:
            check(not row["library"] and bool(target), row)
    inputs = set(origins.values())
    used = {src for t, src in origins.items() if t + ".c" in wrappers}
    check(len(rows) == 66 and len(origins) == 60 and len(inputs) == 46, "copy counts")
    check(inputs - used == {"8202R/dsp3.8202R.jp", "8202R/dsp3.8202R.spdif"}, "unused")
    check(Counter(wrappers.values()) == {
        "libdsp3.a": 47, "libdsp3_aac.a": 2, "libdsp3_dts.a": 10, "libdsp3_ppcm.a": 1
    }, "wrapper counts")
    print("8202R inventory: 60 copies, 46 inputs, 44 used by 54 wrappers, 6 direct binaries")


def sections(obj, name):
    # The reference SDK uses ELF32 little-endian MIPS relocatable objects.
    check(obj[:6] == b"\x7fELF\x01\x01" and struct.unpack_from("<HH", obj, 16) == (1, 8), name)
    offset = struct.unpack_from("<I", obj, 32)[0]
    stride, count, strings = struct.unpack_from("<HHH", obj, 46)
    check(stride == 40 and strings < count and offset + stride * count <= len(obj), name)
    table = [struct.unpack_from("<10I", obj, offset + stride * i) for i in range(count)]
    names = table[strings][4]
    return {obj[names + s[0]:].split(b"\0", 1)[0]: obj[s[4]:s[4] + s[5]]
            for s in table if s[1] == 1}  # SHT_PROGBITS


def archives(root):
    count = matched = 0
    empty = []
    for lib in sorted(root.glob("libdsp3*.a")):
        members = subprocess.check_output(["ar", "t", lib], text=True).splitlines()
        for name in members:
            count += 1
            obj = subprocess.check_output(["ar", "p", lib, name])
            sec = sections(obj, name)
            check(sec.get(b".text") == b"", name)
            ro = sec.get(b".rodata", b"")
            if not ro:
                empty.append(name)
                continue
            image = name[:-2] + ".bin.gz"
            path = root / "MIPS" / image
            packed = (path if path.exists() else root / image).read_bytes()
            check(ro.startswith(packed), name)
            dec = zlib.decompressobj(-15)
            data = dec.decompress(packed, 1 << 20)
            check(dec.eof and dec.unused_data == struct.pack("<II", zlib.crc32(data), len(data)), name)
            matched += 1
    check((count, matched, empty) == (52, 51, ["dsp3rom.d16.cd.mp3.encoder.o"]), "library contents")
    print("8202L: 52 MIPS objects, 51 identical compressed payloads, one empty encoder")


def infrared(sdk):
    root = ROOT / "firmware/modules"
    inc = sdk / "IOP/iop_8202L/8202L_reset/ioprom_reset_8202L_NEC_16312.inc"
    raw = re.sub(rb"/\*.*?\*/", b"", inc.read_bytes(), flags=re.S)
    ref = bytes(int(x, 16) for x in re.findall(rb"0x([a-fA-F0-9]{2})\b", raw))
    for file, pos, base, error in (("iop.bin", 0xBC, 0x4B, 0xFB), ("iop_rst.bin", 0xBA, 0x4D, 0xE8)):
        data = (root / file).read_bytes()
        block = bytearray(ref[0xBA:0xD8])
        check(block[:3] == b"\xcf\x1b\x08" and block[19:22] == b"\xcf\x1b\x04", file)
        if file == "iop.bin":
            # Same receiver layout, relocated zero-page buffer and error target.
            for index in (4, 6, 12, 16, 23, 27):
                block[index] += base - 0x4D
            block[10] = error - (pos + 11)
        check(data[pos:pos + 30] == block and data[pos + 4] == base, file)
        check(pos + 11 + block[10] == error, file)
    print("IOP: both 30-byte receiver sequences match with documented relocations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sdk", type=Path, nargs="?", help="local SPHE8202L checkout")
    args = parser.parse_args()
    inventory(args.sdk)
    if args.sdk:
        head = subprocess.check_output(["git", "-C", args.sdk, "rev-parse", "HEAD"], text=True).strip()
        check(head == REV, f"expected SDK revision {REV}, found {head}")
        archives(args.sdk / "DSP3")
        infrared(args.sdk)
