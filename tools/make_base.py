#!/usr/bin/env python3
"""Build the minimal Mate 9 recovery ramdisk base from a TWRP image.

The base keeps the init scripts, sepolicy and /sbin tools/libraries that
Skyward runs against, and drops TWRP-only files (theme, TWRP binary, ...)
listed in DROP_NAMES. The output keeps the boot header of the input image.

Usage:
  python3 tools/make_base.py --twrp twrp.img --out stock/recovery_ramdisk_base.img
"""
import argparse
import gzip
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack_recovery_huawei as pack


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--twrp", required=True, help="TWRP image for Mate 9")
    parser.add_argument("--out", required=True, help="output base image")
    args = parser.parse_args()

    img = pack.parse_boot_image(Path(args.twrp).read_bytes())
    cpio = gzip.decompress(img["ramdisk"])
    entries = pack.parse_cpio(cpio)
    kept = [e for e in entries
            if not any(e.name == d or e.name.startswith(d + "/") for d in pack.DROP_NAMES)]
    print("base ramdisk: %d of %d entries, %d bytes cpio" %
          (len(kept), len(entries), sum(len(e.data) for e in kept)))

    ramdisk = gzip.compress(pack.write_cpio(kept), 9, mtime=0)
    image = pack.build_boot_image(img, ramdisk, None, "")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(image)
    print("wrote %s (%d bytes, sha256=%s)" %
          (out, len(image), hashlib.sha256(image).hexdigest()))


if __name__ == "__main__":
    main()
