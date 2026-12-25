# Skyward on the Huawei Mate 9 (MHA)

This fork ports [Skyward](README.md) to the Huawei Mate 9 (MHA, Kirin 960 /
hi3660). Skyward itself is by kirklin and its contributors; the upstream A9x
fork this builds on is by Winkmoon.

## The phone

| | |
| --- | --- |
| Models | MHA-TL00 / MHA-AL00 / MHA-L09 / MHA-L29 |
| SoC | HiSilicon Kirin 960 (hi3660), 4.9 kernel |
| Display | 1080×1920, 5.9 in, backlight on `/sys/class/leds/lcd_backlight*` |
| Touch | Goodix, evdev protocol B (kernel predates `EVIOCGMTSLOTS`) |
| Layout | A-only, no `super`, no `metadata`, no `vendor_boot` |
| Firmware | Android 9 (EMUI 9.0), vendor partition, HIDL keymaster@3.0 |
| Boot image | legacy Android boot header v0/v1, `kernel_size = 0` |

The kernel lives in its own `kernel` partition; `recovery_ramdisk` is a boot
image whose ramdisk is the entire recovery environment. The packer starts from
`stock/recovery_ramdisk_base.img`, a minimal base extracted from the generic
TWRP ramdisk (TWRP UI, TWRP binary and stock recovery bloat removed), replaces
its ramdisk contents with Skyward, and keeps the original header, addresses,
page size and cmdline. `tools/make_base.py` reproduces the base from a TWRP
image. No Huawei recovery image is shipped in this repository.

## What the port changes

These are the device-specific adaptations that make stock Skyward run on this
phone. They are already applied in the source tree.

- **Panel**: the A9x port's panel check expects a kernel blob inside
  `recovery_ramdisk`, which this phone does not have. Skyward never flashes
  the kernel, so the check is a no-op here.
- **Backlight**: the panel's backlight node is found by scanning
  `/sys/class/leds/*backlight*` instead of a fixed list of names.
- **Touch**: on the 4.9 kernel `EVIOCGMTSLOTS` does not exist; the driver falls
  back to `EVIOCGABS` with `BTN_TOUCH` for the press state.
- **Terminal**: the shell is `/sbin/sh` (not `/system/bin/sh`), and the 4.9
  kernel has no `pidfd_open`, so a close-on-exec pipe takes over exit detection.
- **Suspend**: the kernel has no `/sys/power/mem_sleep`; suspending from
  recovery reboots to the bootloader, so it is disabled on this device.
- **Battery**: the fuel gauge reports `charge_full_*` in mAh, which Skyward
  would divide by 1000 again; values under 10000 are normalised to µAh.
- **Format data**: the Huawei fstab has no `formattable` flag and no
  `/metadata` partition, so data formatting creates the filesystem named by
  the table and treats metadata as optional.
- **mkfs**: the bundled `mkfs.f2fs` is 1.10.0 and rejects the modern `-g`
  flag; the packer links the tool Skyward expects to the one in the ramdisk
  and the formatter falls back to the older feature set.
- **Legacy mounts**: `/product` is a symlink to a path created only after the
  system partition is mounted; resolution follows the link target directly.
- **WLAN**: the vendor `wpa_supplicant` needs its data directory created and
  waits for `hwservicemanager.ready`, which the device config declares.
- **Encryption**: forced encryption can be removed from advanced settings
  without touching dm-verity. Decrypting an already-encrypted data partition
  in recovery is **not supported** on this device.

## Building

The build is a cargo workspace plus the Huawei packer. With the Android NDK
and `cargo-ndk` installed:

```sh
export ANDROID_NDK_HOME=/path/to/android-ndk

cargo ndk -t arm64-v8a --platform 30 build --locked --release -p skyward
RUSTFLAGS="-C target-feature=+crt-static" \
  cargo ndk -t arm64-v8a --platform 30 build --locked --release \
  -p skyward-system-init --target-dir target/system-init

python3 tools/pack_recovery_huawei.py \
  --stock stock/recovery_ramdisk_base.img \
  --binary target/aarch64-linux-android/release/skyward \
  --system-init target/system-init/aarch64-linux-android/release/system-init \
  --config devices/mha.toml \
  --font resources/fonts/NotoSansSC-Regular.ttf \
  --mono resources/fonts/KirkMono-Regular.ttf \
  --mono-license resources/fonts/KirkMono-OFL.txt \
  --font-license resources/fonts/NotoSansSC-OFL.txt \
  --out out/skyward-mha.img
```

The result is a recovery image for the `recovery_ramdisk` partition.

## Flashing

The bootloader rejects `fastboot flash vendor` and has no
`fastboot reboot recovery`, but `fastboot flash recovery_ramdisk` works and is
the usual way to install a recovery on this phone:

```sh
fastboot flash recovery_ramdisk skyward-mha.img
fastboot reboot
```

Since there is no `fastboot reboot recovery`, hold Volume Up + Power after the
reboot to enter recovery. The image can also be written from a root shell in the
running system, or from a TWRP terminal or an existing recovery:

```sh
adb push skyward-mha.img /data/local/tmp/
adb shell "dd if=/data/local/tmp/skyward-mha.img of=/dev/block/by-name/recovery_ramdisk bs=1M && sync"
adb reboot recovery
```

A stock recovery can be restored by flashing the original `recovery_ramdisk`
image back the same way, or with eRecovery.
