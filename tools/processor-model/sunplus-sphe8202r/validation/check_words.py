"""Assemble ADSP-218x probes and compare actual linked PM bytes to SPHE8202R."""

import csv
import os
from pathlib import Path
import re
import struct
import subprocess as sp

HERE = Path(__file__).resolve().parent
os.chdir(HERE)

OUT = HERE / "build" / "out"
OUT.mkdir(parents=True, exist_ok=True)
BIN = HERE / "build/bin"


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def run(*args):
    sp.run(args, cwd=OUT, check=True, timeout=30)


def translate_probes():
    # Only for these small leaf functions. Do not silently drop unsupported directives.
    run(BIN / "g21", "-B" + str(BIN) + "/", "-O", "-S", "../../probes.c", "-o", "probes.asm")
    output = []
    for line in (OUT / "probes.asm").read_text().splitlines():
        line = line.partition("!")[0].strip()
        if not line or line in (
            ".ENDMOD;",
            ".external ___lib_save_frame;",
            ".external ___lib_restore_frame;",
        ):
            continue
        if line.startswith(".MODULE/RAM"):
            line = ".section/pm program0;"
        elif line.startswith(".entry"):
            line = ".global " + line.split()[1]
        elif line.startswith("."):
            raise ValueError(line)
        output.append(line)
    require(sum(line.startswith(".global ") for line in output) == 6, "C probe count")
    return output


def assemble(name, lines):
    (OUT / (name + ".dsp")).write_text("\n".join(lines) + "\n")
    run(BIN / "as218x", "-l", name + ".lst", "-o", name + ".o", name + ".dsp")
    run(BIN / "ld21", "-T", BIN / "ADSP-2181.ldf", "-o", name + ".elf", name + ".o")
    data = (OUT / (name + ".elf")).read_bytes()
    require(
        data[:6] == b"\x7fELF\x01\x01" and struct.unpack_from("<HH", data, 16) == (2, 0x6423),
        "expected ADSP-218x executable",
    )
    (phoff,) = struct.unpack_from("<I", data, 28)
    require(struct.unpack_from("<HH", data, 42) == (32, 1), "expected one segment")
    kind, offset, addr, _, size, _, flags, _ = struct.unpack_from("<8I", data, phoff)
    pm = data[offset : offset + size]
    require(
        kind == 1 and flags & 1 and addr == 0x30 and len(pm) == size and size > 0 and size % 3 == 0,
        "unexpected PM segment",
    )
    (OUT / (name + ".pm")).write_bytes(pm)
    words = [pm[i : i + 3].hex().upper() for i in range(0, size, 3)]
    listing = (OUT / (name + ".lst")).read_text()
    require(
        words == re.findall(r"^[0-9A-F]{4}\s+([0-9A-F]{6})\s", listing, re.M),
        "linked payload differs from assembler listing",
    )
    return words


def main():
    sp.run(["sha256sum", "--check", "--quiet", "SHA256SUMS"], cwd=HERE / "build", check=True)
    cw = assemble("probes", translate_probes())
    require("22690F" in cw, "missing expected addition")
    print("C probes: 6 functions,", len(cw), "linked PM words")
    cases = [line.split(" ", 1) for line in Path("cases.txt").read_text().splitlines()]
    targets, statements = zip(*cases)
    require(len(set(targets)) == len(cases) == 39, "case count")
    require(
        all(re.fullmatch(r"[a-z0-9(), =+*\-]+;", s) for s in statements),
        "expected one mnemonic instruction per line",
    )
    actual = assemble("candidates", [".section/pm program0;", *statements])
    require(len(actual) == len(cases), "instruction count")
    emitted = dict(zip(targets, actual))
    mismatch = {k: v for k, v in emitted.items() if k != v}
    require(mismatch == {"5001A2": "5000A2"}, str(mismatch))
    from firmware_pm import profile

    sites = set()
    seen_words = set()
    exact = 0
    with open("sites.tsv") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            slot = int(row["slot"])
            pc = int(row["pm_word"], 16)
            key = slot, pc
            require(key not in sites, f"duplicate {key}")
            sites.add(key)
            image = profile(slot)
            word = image[3 * pc : 3 * pc + 3].hex().upper()
            require(word == row["word_be24"], f"firmware mismatch {key}")
            seen_words.add(word)
            exact += emitted[word] == word
    require(len(sites) == 55 and exact == 48, "unexpected comparison result")
    require(seen_words == set(targets), "candidate inventory")
    print("Distinct words: 38/39, sites: 48/55. Firmware vs assembler:", mismatch)


if __name__ == "__main__":
    main()
