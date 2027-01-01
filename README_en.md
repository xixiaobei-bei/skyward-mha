![Skyward Recovery](assets/hero.jpg)

# Skyward

English | [简体中文](README.md)

Skyward is a recovery written in Rust, from scratch.

<p align="center">
  <img src="assets/home.png" width="30%" alt="Home">
  <img src="assets/settings-dark.png" width="30%" alt="Settings in dark mode">
  <img src="assets/time-zone.png" width="30%" alt="Time zone">
</p>

## Features

### Dual boot

![One phone holds two systems](slides/en/out/01-dual-boot.png)

![A switch rewrites only two partitions](slides/en/out/02-dual-boot-partitions.png)

How a second system is packaged and started is in
[How dual boot works](#how-dual-boot-works).

### Decryption

![Decrypt data with the screen lock](slides/en/out/03-decrypt.png)

This port does not offer decryption; see [This port](#this-port).

### Installing

![Four kinds of packages from three places](slides/en/out/04-install.png)

Install scripts get `7za` and `zstd`, which ROMs with a super image compressed by
zstd use to flash it, and an `unzip` whose `-p` streams the image as it reads it.
They also get `avbctl` and `resetprop`, to turn off verified boot's checks and to
read and set properties.

### Online updates

![Update the system and Skyward online](slides/en/out/05-updates.png)

### Backup and restore

![Back up the system, apps and IMEI](slides/en/out/06-backup.png)

### File manager

![Manage the phone's files in Skyward](slides/en/out/07-files.png)

### Terminal

![Run a root shell right on the phone](slides/en/out/08-terminal.png)

### Connecting a computer

![Move files and flash partitions over USB](slides/en/out/09-computer.png)

### Wiping data

![Every choice says what it wipes](slides/en/out/10-wipe.png)

### Replacing the stock recovery

![Skyward does what the system asks](slides/en/out/11-requests.png)

### Search

![Type a few letters to find a feature](slides/en/out/12-search.png)

### Advanced

![When something breaks, fix it here first](slides/en/out/13-tools.png)

### About phone

![Check battery health and charge cycles](slides/en/out/14-specs.png)

### Other features

- Reboot to system, recovery, fastboot, bootloader or EDL, and switch slots
- Light and dark themes
- 15 languages: 简体中文, 繁體中文, English, Türkçe, Русский, Українська, Español,
  Português (Brasil), Bahasa Indonesia, Tiếng Việt, Deutsch, Français, Italiano,
  Polski and 日本語. Skyward starts in the system's language where it speaks it,
  and in English otherwise

### Without a system

![Skyward starts even without a system](slides/en/out/15-no-system.png)

## This port

| Device | Model code |
| --- | --- |
| Huawei Mate 9 (MHA-TL00 / MHA-AL00) | MHA |

The phone is a HiSilicon Kirin 960 (hi3660) machine with the Android 9 era
partition layout: A-only, no `super`, no `metadata`, no `vendor_boot`. The kernel
lives in its own `kernel` partition, and `recovery_ramdisk` is a legacy boot
image whose ramdisk is the whole recovery environment. This port runs the
phone's own kernel, draws the pages on its framebuffer, and brings Wi-Fi up
through the vendor's supplicant.

The data partition uses Huawei's SDP encryption on top of Android file-based
encryption. Its CE key is bound to the TEE and cannot be unlocked in recovery,
so this port does not decrypt data. It can still format data and clear the
forced-encryption flags from the fstab; dm-verity is left untouched. What the
port changes and why is written down in [PORTING.md](PORTING.md).

Skyward is by kirklin and its contributors. The source tree comes from the skyward fork by Xinran (Winkmoon); the Mate 9
device configuration and packer are described in [PORTING.md](PORTING.md).

## Installing Skyward

The phone needs an unlocked bootloader. Download `skyward-mha.img` from this
repository's Releases and flash it to the `recovery_ramdisk` partition — that is
the name Huawei gives the recovery partition:

```sh
fastboot flash recovery_ramdisk skyward-mha.img
```

Huawei's bootloader has no `fastboot reboot recovery`, so after flashing, reboot
with `fastboot reboot` and hold Volume Up + Power until Skyward appears.

The image can also be written from a root shell in the running system, or from a
TWRP terminal or an existing recovery:

```sh
adb push skyward-mha.img /data/local/tmp/
adb shell "dd if=/data/local/tmp/skyward-mha.img of=/dev/block/by-name/recovery_ramdisk bs=1M && sync"
adb reboot recovery
```

Skyward starts in Chinese. Its adb is a root shell that needs no authorization on
the phone. There is no super partition on this phone, so the dual-boot pages are
not offered.

The data partition cannot be decrypted in recovery, so it stays encrypted and
unreadable there. The advanced menu can format it and clear its forced-encryption
flags; neither operation touches dm-verity.

## How dual boot works

Skyward installs a second system beside the one in the phone's own partitions,
whether that is the installed system or a custom ROM, and switches between them from **Dual boot**
on its home page. The second system's root is a file in the data partition that the
filesystem may neither move nor delete, read and written through the partition
itself; the boot images of both systems are kept in another such file. A switch
writes only the boot and init_boot partitions of the slot that starts next, and
keeps each step on /metadata first, so a switch cut off by a loss of power is
finished when Skyward next starts. vendor_boot, dtbo, recovery, vbmeta, the firmware
and super stay as they are, and the second system starts with the installed
system's vendor_boot and dtbo.

Before anything else writes the boot partitions, Skyward puts the installed system's
boot images back: an install, a slot switch, fastboot, a factory reset, and a backup
or restore of the boot partitions. The second system waits while a system update is
still to be merged, and backups of the data partition leave it out.

A second system installs from a zip on the Install page, as any other package does:

| File | What it holds |
| --- | --- |
| `system.toml` | `id`, `name`, `version` and `filesystem`; `init`, the program the root starts with, `/sbin/init` unless given; `minimum`, the least room the root takes, in bytes |
| `boot.img` | The kernel the bootloader starts |
| `rootfs.img` | The root filesystem's image, of the `filesystem` named |
| `init_boot.img` | Only for a system with a first ramdisk of its own |

A system without an init_boot image of its own starts from one Skyward makes. Its
program loads the installed system's first-stage kernel modules the way that
system's first stage loads them, with their soft dependencies and the settings the
kernel command line gives them, finds the root in the data partition, mounts it and
starts `init` there. If anything stops it, it brings Skyward up, as a failed start
of the installed system ends in the recovery: it leaves the reason in misc, unpacks
the ramdisk of the slot's recovery partition over its own, as the kernel unpacks it
when the bootloader starts the recovery, and hands over to Skyward's first program,
so Skyward comes up however the bootloader treats a restart. Skyward shows why, and
the second system still starts next until the user switches on Dual boot. A start
that stops moving restarts into the recovery instead, and a phone restarted before
the hand-over finds the same request in misc at its next start, which brings
Skyward up before anything else. Where Skyward comes up neither way, the phone stays
where it stopped, and never starts the same again and again. A system with a first
ramdisk of its own finds Skyward's program at `/skyward/map`, which lays the root
out as a block device and prints its node. Each switch to the second system writes
its init_boot image with the program of the Skyward that switches, so an updated
Skyward starts it with the new program.

A running system switches by writing `boot-recovery` with
`--switch_system=installed`, or `--switch_system=` and the second system's `id`, to
misc, and restarting into recovery. Where the bootloader starts the slot again, as
the 13 Ultra's can with a USB cable in, Skyward's program finds the request in misc
at the next start and brings Skyward up before anything else.

## Building

Skyward builds with the version of Rust that `rust-toolchain.toml` names, with its
`aarch64-linux-android` target, the Android NDK r29 and
[cargo-ndk](https://github.com/bbqsrc/cargo-ndk). The recovery service is built for
the phone, and the packer for the computer:

```sh
cargo ndk -t arm64-v8a --platform 30 build --release -p skyward
cargo build --release -p skyward-pack
```

The second system's first program runs before any library is there to load, so it
is built as a static program:

```sh
RUSTFLAGS="-C target-feature=+crt-static" cargo ndk -t arm64-v8a --platform 30 build --release -p skyward-system-init --target-dir target/system-init
```

This fork's build is triggered manually in GitHub Actions and publishes a draft
release with the flashable image; the same steps run on a computer. The base
image `stock/recovery_ramdisk_base.img` is a minimal ramdisk assembled from the
generic TWRP ramdisk (init, sepolicy, the `/sbin` tools and libraries Skyward
needs; TWRP themes and the TWRP binary removed), reproducible with
`tools/make_base.py`. `tools/pack_recovery_huawei.py` adds Skyward on top of
the base and keeps the original boot header, addresses, page size and cmdline:

```sh
python3 tools/pack_recovery_huawei.py \
  --stock stock/recovery_ramdisk_base.img \
  --binary target/aarch64-linux-android/release/skyward \
  --system-init target/system-init/aarch64-linux-android/release/system-init \
  --config devices/mha.toml \
  --font resources/fonts/NotoSansSC-Regular.ttf \
  --font-license resources/fonts/NotoSansSC-OFL.txt \
  --mono resources/fonts/KirkMono-Regular.ttf \
  --mono-license resources/fonts/KirkMono-OFL.txt \
  --out out/skyward-mha.img
```

What the packer has to keep in mind on this phone — the legacy boot header and
the ramdisk layout — is written down in [PORTING.md](PORTING.md).

Tests and lints run on the computer; what runs only on the phone is linted for it:

```sh
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cargo ndk -t arm64-v8a --platform 30 clippy --workspace --all-targets -- -D warnings
```

The tests whose names start with `on_the_phone` make filesystems, mount them and
set encryption keys, which only a phone does. With a phone in Skyward attached over
adb, its data partition open, `cargo ndk` pushes each test program to the phone and
runs it there, one test at a time:

```sh
cargo ndk -t arm64-v8a --platform 30 test -p skyward -p skyward-block -p skyward-files -p skyward-mtp on_the_phone -- --test-threads=1
```

`skyward-preview` draws the pages on the computer, as PNG files, without a phone:
each page whole, as a long screenshot shows it, in the states it can be in, and the
screen at moments of touches and motion. `--lang` picks the language by a locale
such as `en` or `zh-TW`:

```sh
cargo run --release -p skyward-preview -- target/preview --lang en
```

### Translations

Each language's texts are one file in `crates/skyward-ui/locales`, named by its
locale: `tr.toml`, `pt-BR.toml`. `en.toml` is the reference, with a comment on
where each text shows. The build reads every file and stops on a text that is
missing, or that names a value in braces the English text does not.

To correct a translation, change its text in the language's file. To check how it
looks, draw the pages in that language with `skyward-preview --lang`. With each
page, it says which texts did not fit their place: `cut short in` for a text that
ends in an ellipsis, `set at 80% in` for a label set smaller to fit its key, button
or slider, `past the edge in` for a text that runs off the screen, and `overlap in`
for two texts that run into each other.

## License

[AGPL-3.0-or-later](LICENSE)

Skyward is by kirklin and its contributors: <https://github.com/kirklin/skyward>.
The source tree comes from the skyward fork by Xinran (Winkmoon):
<https://github.com/Winkmoon/skyward>.
