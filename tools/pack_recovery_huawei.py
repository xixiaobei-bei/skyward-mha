#!/usr/bin/env python3
"""Build a Skyward recovery image for Huawei Mate 9 (MHA, Kirin 960 / hi3660).

Huawei recovery_ramdisk layout: Android boot image header v0 with
kernel_size = 0 (kernel lives in the separate kernel partition), a single
gzip ramdisk, page size 2048, no AVB footer, no dtb. The bootloader loads the
kernel from the kernel partition and this ramdisk from recovery_ramdisk.

This packer mirrors crates/skyward-pack but for that legacy header: it parses
the header, edits the ramdisk CPIO in place (drops TWRP leftovers, installs the
Skyward binary, config, fonts and commands), recompresses it and rebuilds the
image with the original addresses/page size/cmdline. No AVB footer.

Run from the repository root. The recovery base image is shipped in
stock/recovery_ramdisk_base.img and can be rebuilt from a TWRP image with
tools/make_base.py.

  python3 tools/pack_recovery_huawei.py \
    --stock stock/recovery_ramdisk_base.img \
    --binary target/aarch64-linux-android/release/skyward \
    --system-init target/system-init/aarch64-linux-android/release/system-init \
    --config device/mha.toml \
    --font resources/fonts/NotoSansSC-Regular.ttf \
    --mono resources/fonts/KirkMono-Regular.ttf \
    --mono-license resources/fonts/KirkMono-OFL.txt \
    --font-license resources/fonts/NotoSansSC-OFL.txt \
    --out out/skyward-mha.img
"""
import argparse, gzip, hashlib, io, os, struct, sys

MAGIC = b"ANDROID!"
CPIO_MAGIC = b"070701"
S_IFMT, S_IFDIR, S_IFREG, S_IFLNK = 0o170000, 0o040000, 0o100000, 0o120000

# Huawei ramdisk puts recovery at /sbin/recovery; commands link to it.
RECOVERY = "sbin/recovery"
CONFIG = "skyward/device.toml"
FONT = "skyward/NotoSansSC-Regular.ttf"
FONT_LICENSE = "skyward/NotoSansSC-OFL.txt"
MONO = "skyward/KirkMono-Regular.ttf"
MONO_LICENSE = "skyward/KirkMono-OFL.txt"
SYSTEM_INIT = "skyward/system-init"
COMMANDS = ["system/bin/7za", "system/bin/avbctl", "system/bin/resetprop",
            "system/bin/unzip", "system/bin/zstd"]
PROP_DEFAULT = "prop.default"
TASK_PROFILES = "system/etc/task_profiles.json"
MTP_RC = "system/etc/init/skyward-mtp.rc"
BUILD_VERSION = ["ro.build.version.release", "ro.build.version.security_patch",
                 "ro.vendor.build.security_patch"]

# TWRP leftovers to drop: its own UI tree and bolted-on scripts, replaced by
# Skyward. Keep the libraries/init/adbd/SELinux policy that Skyward reuses.
DROP_NAMES = {
    # TWRP-only files stripped when extracting the recovery base; none of
    # them is used by Skyward.
    "twres", "twrp", "teamwin", "twrp_ramdisk-timestamp",
    "relink_binaries-timestamp", "relink_libraries-timestamp",
    "sbin/twrp", "sbin/teamwin", "sbin/fixdataencryption.sh",
    "sbin/libtwadbbu.so", "sbin/libtwrpdigest.so", "sbin/libminuitwrp.so",
    "sbin/libaosprecovery.so", "sbin/libcrecovery.so",
    "sbin/recovery",  # added by the packer below
    "sbin/ntfs-3gd",   # TWRP NTFS helper
}
# Empty placeholders for init scripts that would otherwise start TWRP helpers.
EMPTY_FILES = {
    # Keep a harmless, non-critical oeminfo_nvm definition so the critical
    # one in the vendor partition's init.recovery.huawei.rc cannot take
    # effect. Huawei's vendor rc starts oeminfo_nvm on fs; its seclabel is
    # invalid under Skyward's sepolicy and a critical service failing 4x
    # reboots to bootloader. The stock TWRP ships this same guard.
    "init.recovery.kirin970.rc": (
        "service oeminfo_nvm /sbin/true\n"
        "    disabled\n"
        "    seclabel u:r:recovery:s0\n"
    ),
    "init.recovery.vold_decrypt.rc": "# Skyward: decryption is handled by Skyward.\n",
}

def die(msg):
    sys.stderr.write("pack_huawei: " + msg + "\n"); sys.exit(1)

def align(n, unit):
    return (n + unit - 1) // unit * unit

# ---- Android boot image header v0/v1 (Huawei) ----
def parse_boot_image(data):
    if data[:8] != MAGIC:
        die("not an Android boot image (magic %r)" % data[:8])
    (ks, ka, rs, ra, ss, sa, ta, ps, spare1, spare2) = struct.unpack_from("<10I", data, 8)
    os_ver = struct.unpack_from("<I", data, 48)[0]
    name = data[52:68].decode("utf-8", "replace").rstrip("\0")
    cmd = data[68:580].decode("utf-8", "replace").rstrip("\0")
    print("header: kernel=%d@%#x ramdisk=%d@%#x page=%d os_ver=%#x name=%r" %
          (ks, ka, rs, ra, ps, os_ver, name))
    print("cmdline: %s" % cmd[:200])
    off = align(ps, ps)
    kernel = data[off:off + ks]
    off = align(off + ks, ps)
    ramdisk = data[off:off + rs]
    if len(ramdisk) != rs:
        die("ramdisk runs past the end of the image")
    return {"header": data[:ps], "page_size": ps, "kernel": kernel,
            "ramdisk": ramdisk, "name": name, "cmd": cmd,
            "ka": ka, "ra": ra, "ta": ta, "ks": ks, "rs": rs}

def build_boot_image(d, ramdisk, kernel=None, extra_cmd=None):
    hdr = bytearray(d["header"])
    ks = len(kernel) if kernel is not None else d["ks"]
    rs = len(ramdisk)
    struct.pack_into("<10I", hdr, 8, ks, d["ka"], rs, d["ra"], 0, 0, d["ta"],
                     d["page_size"], 0, 0)
    cmd = d["cmd"]
    if extra_cmd:
        cmd = (cmd + " " + extra_cmd).strip()
    hdr[68:68 + 512] = cmd.encode()[:512].ljust(512, b"\0")
    out = bytearray()
    out += hdr
    if kernel:
        out += kernel
        out += b"\0" * (align(len(out), d["page_size"]) - len(out))
    out += ramdisk
    out += b"\0" * (align(len(out), d["page_size"]) - len(out))
    return bytes(out)

# ---- CPIO editing ----
class Entry:
    __slots__ = ("ino","mode","uid","gid","nlink","mtime","devmaj","devmin",
                 "rdevmaj","rdevmin","name","data")
    def __init__(self, ino,mode,uid,gid,nlink,mtime,devmaj,devmin,rdevmaj,rdevmin,name,data):
        self.ino,self.mode,self.uid,self.gid,self.nlink,self.mtime = ino,mode,uid,gid,nlink,mtime
        self.devmaj,self.devmin,self.rdevmaj,self.rdevmin = devmaj,devmin,rdevmaj,rdevmin
        self.name,self.data = name,data
    def is_dir(self): return self.mode & S_IFMT == S_IFDIR
    def is_link(self): return self.mode & S_IFMT == S_IFLNK

def parse_cpio(buf):
    entries, i = [], 0
    while True:
        if buf[i:i+6] != CPIO_MAGIC:
            die("bad cpio magic at %d: %r" % (i, buf[i:i+6]))
        f = [int(buf[i+6+8*n:i+14+8*n], 16) for n in range(13)]
        (ino,mode,uid,gid,nlink,mtime,fsz,devmaj,devmin,rdevmaj,rdevmin,nsz,_) = f
        na = i + 110
        name = buf[na:na+nsz-1].decode("utf-8", "surrogateescape")
        da = align(na+nsz, 4)
        i = align(da+fsz, 4)
        if name == "TRAILER!!!": break
        entries.append(Entry(ino,mode,uid,gid,nlink,mtime,devmaj,devmin,rdevmaj,rdevmin,name,buf[da:da+fsz]))
    return entries

def write_cpio(entries):
    out = bytearray()
    def put(e):
        name = e.name.encode("utf-8", "surrogateescape") + b"\0"
        f = [e.ino,e.mode,e.uid,e.gid,e.nlink,e.mtime,len(e.data),e.devmaj,
             e.devmin,e.rdevmaj,e.rdevmin,len(name),0]
        out.extend(CPIO_MAGIC + b"".join(b"%08X" % x for x in f))
        out.extend(name)
        out.extend(b"\0" * (align(len(out),4)-len(out)))
        out.extend(e.data)
        out.extend(b"\0" * (align(len(out),4)-len(out)))
    for e in entries: put(e)
    put(Entry(0,0,0,0,1,0,0,0,0,0,"TRAILER!!!",b""))
    out.extend(b"\0" * (align(len(out),512)-len(out)))
    return bytes(out)

def find(es, name):
    for e in es:
        if e.name == name: return e
    return None

def replace_or_add(es, name, mode, data):
    e = find(es, name)
    if e is not None:
        if not (e.mode & S_IFMT == S_IFREG):
            die("%s exists but is not a regular file" % name)
        e.data, e.mode = data, S_IFREG | mode
        return
    add_file(es, name, mode, data)

def add_dirs(es, name):
    parts = name.split("/")[:-1]
    for n in range(1, len(parts)+1):
        p = "/".join(parts[:n])
        if find(es, p) is None:
            es.append(Entry(0,S_IFDIR|0o755,0,0,2,0,0,0,0,0,p,b""))

def add_file(es, name, mode, data):
    if find(es, name) is not None: die("%s already in ramdisk" % name)
    add_dirs(es, name)
    es.append(Entry(0,S_IFREG|mode,0,0,1,0,0,0,0,0,name,data))

def add_link(es, name, target):
    e = find(es, name)
    if e is not None:
        e.mode, e.data = S_IFLNK|0o755, target.encode(); return
    add_dirs(es, name)
    es.append(Entry(0,S_IFLNK|0o755,0,0,1,0,0,0,0,0,name,target.encode()))

PROP_OVERRIDES = {"ro.adb.secure"}

def without_version_lines(props):
    drop = PROP_OVERRIDES | set(BUILD_VERSION)
    return b"\n".join(l for l in props.split(b"\n")
                      if l.split(b"=")[0].decode("utf-8","replace") not in drop)

def edit_ramdisk(ramdisk, args):
    try: cpio = gzip.decompress(ramdisk)
    except OSError as e: die("stock ramdisk is not gzip: %s" % e)
    entries = parse_cpio(cpio)
    print("stock ramdisk: %d entries, %d bytes cpio" % (len(entries), len(cpio)))
    kept, dropped = [], 0
    for e in entries:
        drop = any(e.name == d or e.name.startswith(d + "/") for d in DROP_NAMES)
        if drop:
            dropped += 1; continue
        if e.name in EMPTY_FILES: e.data = EMPTY_FILES[e.name].encode()
        kept.append(e)
    entries = kept
    print("dropped %d TWRP entries, %d remain" % (dropped, len(entries)))

    if find(entries, RECOVERY) is None:
        # It was in DROP_NAMES; add it fresh at the same path.
        add_dirs(entries, RECOVERY)
    replace_or_add(entries, RECOVERY, 0o755, args.binary)
    add_file(entries, SYSTEM_INIT, 0o755, args.system_init)
    add_file(entries, CONFIG, 0o644, args.config)
    add_file(entries, FONT, 0o644, args.font)
    add_file(entries, MONO, 0o644, args.mono)
    if args.mono_license: add_file(entries, MONO_LICENSE, 0o644, args.mono_license)
    if args.font_license: add_file(entries, FONT_LICENSE, 0o644, args.font_license)
    for c in COMMANDS: add_link(entries, c, RECOVERY)
    # Some recovery ramdisks keep the dynamic linker in /sbin while
    # Skyward is built with /system/bin/linker64 as its interpreter.
    # Bridge only when the target exists and /system/bin has no real file:
    # the stock Huawei ramdisk ships the real linker there and overwriting
    # it leaves every dynamic binary in the image unable to start.
    if find(entries, "system/bin/linker64") is None and find(entries, "sbin/linker64") is not None:
        add_link(entries, "system/bin/linker64", "/sbin/linker64")
    if find(entries, "system/bin/linker") is None and find(entries, "sbin/linker") is not None:
        add_link(entries, "system/bin/linker", "/sbin/linker")
    # Skyward's tools::find() looks for make_f2fs/mke2fs under /system/bin,
    # while some ramdisks keep mkfs.f2fs/mke2fs under /sbin. Bridge missing
    # paths without clobbering real binaries that are already there.
    if find(entries, "system/bin/make_f2fs") is None and find(entries, "sbin/mkfs.f2fs") is not None:
        add_link(entries, "system/bin/make_f2fs", "/sbin/mkfs.f2fs")
    if find(entries, "system/bin/mke2fs") is None:
        if find(entries, "sbin/mke2fs") is not None:
            add_link(entries, "system/bin/mke2fs", "/sbin/mke2fs")
        elif find(entries, "sbin/mke2fs_static") is not None:
            add_link(entries, "system/bin/mke2fs", "/sbin/mke2fs_static")
    if find(entries, TASK_PROFILES) is None:
        add_file(entries, TASK_PROFILES, 0o644, args.task_profiles)
    add_file(entries, MTP_RC, 0o644, args.mtp_rc)
    # Huawei recovery usb.rc never removes configfs function symlinks when
    # switching sys.usb.config, and has no sideload configuration. Skyward
    # takes over the adb functionfs itself and asks init for "sideload".
    rc = find(entries, "init.recovery.usb.rc")
    if rc is not None:
        text = rc.data.decode("utf-8")
        none = "on property:sys.usb.config=none && property:sys.usb.configfs=1\n"
        if none in text and "sys.usb.config=sideload" not in text:
            udc = "    write /config/usb_gadget/g1/UDC \"none\"\n"
            i = text.index(none)
            j = text.index(udc, i) + len(udc)
            clean = "".join("    rm /config/usb_gadget/g1/configs/b.1/f%d\n" % n for n in range(1, 7))
            text = text[:j] + clean + text[j:]
            adb = "on property:sys.usb.config=adb && property:sys.usb.configfs=1\n"
            if adb in text:
                i = text.index(adb)
                j = text.index(udc, i) + len(udc)
                text = text[:j] + clean + text[j:]
            text += (
                "on property:sys.usb.config=sideload && property:sys.usb.configfs=1\n"
                "    write /config/usb_gadget/g1/UDC \"none\"\n"
                "    write /config/usb_gadget/g1/configs/b.1/strings/0x409/configuration \"sideload\"\n"
                "    write /config/usb_gadget/g1/idVendor 0x12d1\n"
                "    write /config/usb_gadget/g1/idProduct 0x103A\n"
                "    symlink /config/usb_gadget/g1/functions/ffs.adb /config/usb_gadget/g1/configs/b.1/f1\n"
                "    write /sys/devices/virtual/android_usb/android0/port_mode 2\n"
                "    write /config/usb_gadget/g1/UDC ${sys.usb.controller}\n"
                "    setprop sys.usb.state ${sys.usb.config}\n"
            )
            rc.data = text.encode("utf-8")

    prop = find(entries, PROP_DEFAULT)
    if prop is not None:
        edited = without_version_lines(prop.data)
        if not edited.endswith(b"\n"): edited += b"\n"
        edited += b"ro.adb.secure=0\n"
        prop.data = edited

    archive = write_cpio(entries)
    compressed = gzip.compress(archive, 9, mtime=0)
    print("new ramdisk: %d entries, %d bytes cpio, %d bytes gzip" %
          (len(entries), len(archive), len(compressed)))
    return compressed

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stock", required=True)
    p.add_argument("--kernel", help="optional kernel to embed (gzip or raw)")
    p.add_argument("--binary", required=True)
    p.add_argument("--system-init", required=True)
    p.add_argument("--config", required=True)
    p.add_argument("--font", required=True)
    p.add_argument("--font-license")
    p.add_argument("--mono", required=True)
    p.add_argument("--mono-license")
    p.add_argument("--mtp-rc", default="crates/skyward-pack/src/mtp.rc")
    p.add_argument("--task-profiles", default="crates/skyward-pack/src/task_profiles.json")
    p.add_argument("--extra-cmd", default="")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    def rd(x): return open(x,"rb").read()
    a.binary, a.system_init = rd(a.binary), rd(a.system_init)
    a.config, a.font, a.mono = rd(a.config), rd(a.font), rd(a.mono)
    a.font_license = rd(a.font_license) if a.font_license else None
    a.mono_license = rd(a.mono_license) if a.mono_license else None
    a.mtp_rc, a.task_profiles = rd(a.mtp_rc), rd(a.task_profiles)
    stock = rd(a.stock)
    print("stock image: %d bytes sha256=%s" % (len(stock), hashlib.sha256(stock).hexdigest()))
    img = parse_boot_image(stock)
    kernel = None
    if a.kernel:
        kernel = rd(a.kernel)
        if kernel[:2] != b"\x1f\x8b":
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as g:
                g.write(kernel)
            kernel = buf.getvalue()
        print("kernel: %d bytes gzip" % len(kernel))
    ramdisk = edit_ramdisk(img["ramdisk"], a)
    image = build_boot_image(img, ramdisk, kernel, a.extra_cmd)
    print("boot image: %d bytes" % len(image))
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    open(a.out,"wb").write(image)
    print("wrote %s (sha256=%s)" % (a.out, hashlib.sha256(image).hexdigest()))

if __name__ == "__main__": main()
