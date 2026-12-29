"""Read the factory ROM slot table and the matching compressed profile from drv_other."""

from functools import lru_cache
from pathlib import Path
import struct
import zlib

MODULES = Path(__file__).resolve().parents[4] / "firmware/modules"
BASE = 0x80775800


@lru_cache
def profile(slot):
    if not 0 <= slot < 32:
        raise ValueError(slot)
    rom = (MODULES / "rom12.bin").read_bytes()
    drv = (MODULES / "drv_other.bin").read_bytes()
    desc = struct.unpack_from("<I", rom, 0x12544 + 4 * slot)[0] - BASE
    if not 0 <= desc <= len(drv) - 12:
        raise ValueError(f"descriptor outside drv_other for slot {slot}")
    start = struct.unpack_from("<I", drv, desc)[0] - BASE
    if not 0 <= start < desc - 8:
        raise ValueError(f"bad pointer for slot {slot}")
    dec = zlib.decompressobj(-15)
    data = dec.decompress(drv[start:desc], 1 << 20)
    trailer = struct.pack("<II", zlib.crc32(data), len(data))
    if not dec.eof or not dec.unused_data.startswith(trailer) or len(dec.unused_data) > 11:
        raise ValueError(f"DEFLATE or CRC/size mismatch for slot {slot}")
    if len(data) % 3 != 2 or not data.endswith(bytes(2)):
        raise ValueError(f"unexpected PM tail for slot {slot}")
    return data[:-2]
