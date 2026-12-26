# Mainline Linux on the moto pad 2026 (XT2575, MediaTek MT6835)

> [!WARNING]
> **This is a heavily work-in-progress port with heavy AI assistance**, including
> lots of help tinkering with the hardware and drafting patches from Claude Opus 5.5,
> GPT-6.3-Astra, and Gemini 4 Neon. **Buyer beware!** I have tested the code,
> but I have not fully reviewed it. The patches are written to be _upstream-shaped_.
>
> **Self-reviewed, edited, upstream-ready** versions will be gradually submitted
> to the LKML. See [the section below on this](https://github.com/jimmielin/xt2575-mainline-linux#upstreaming).

Work-in-progress support for the Motorola moto pad 2026 (XT2575-4, Lenovo
project `sycamore`, rebranded Lenovo Idea Tab / Tab K11 Gen 2) in mainline Linux.

The SoC is a MediaTek MT6835 (Dimensity 6300), which mainline does not support yet.

Today Linux 7.4 plus about 300 patches boots Arch Linux ARM from the
internal UFS storage into KDE Plasma 6, with display, GPU, touch, Wi-Fi,
audio, battery charging and suspend working. The patches are being sent
upstream gradually. Until they land (it will take several kernel version cycles,
and some patches may never be merged), this repository and the kernel branch
are the way to build it.

**Feedback and comments, especially on hardware variants welcome**, feel free to
also send patches, but beware that due to my limited understanding of all the
subsystems involved, I will likely be relying on AI to assist with understanding
your patch.

> [!WARNING]
> This replaces Android on the tablet's slot A and erases the `userdata`
> partition. It needs an [unlocked bootloader](https://github.com/Mattcabrices/moto-pad-2026-xt2575-4-unlock), and the bootloader behaves in
> ways that can **leave the tablet in a boot loop** that only a preloader-level
> tool can fix. Read [docs/booting.md](docs/booting.md) before flashing
> anything.

## Where things are

| What | Where |
|---|---|
| Kernel tree | commit [`96ac02f92f0c`](https://github.com/jimmielin/linux/tree/96ac02f92f0c92c0814860269391f602511ab4c9) of `jimmielin/linux`, on top of `v7.4`, which this repository describes. The branch [`xt2575-mainline`](https://github.com/jimmielin/linux/tree/xt2575-mainline) is rebased and force-pushed, so it can be ahead of this commit |
| The same series as patches | [`patches/`](patches/) (`git format-patch v7.4..xt2575-mainline`; apply with `git am --empty=keep`, since empty commits titled `==== xt2575: ... ====` divide the series into sections: upstream applied, sent, prepared, others' patches from the lists, carry, hacks) |
| Boot image build | [`mkimages.sh`](mkimages.sh), [`dtbo/`](dtbo/), [`initramfs/`](initramfs/) |
| U-Boot as a second stage (optional) | [`bootloader/`](bootloader/): U-Boot patches, image and `/boot` install scripts, `fastboot boot` helper |
| Root filesystem additions | [`rootfs-overlay/`](rootfs-overlay/), [`ucm2/`](ucm2/) (ALSA UCM), [`tools/tablet/`](tools/tablet/) (Plasma session, Wi-Fi and Bluetooth bring-up) |
| Wi-Fi and Bluetooth drivers (out of tree) | [`connsys/`](connsys/) |
| Host tools | [`tools/`](tools/), [`mtk/`](mtk/), [`udev/`](udev/) |
| Notes | [`docs/booting.md`](docs/booting.md) (bootloader, images, recovery), [`docs/u-boot.md`](docs/u-boot.md) (U-Boot after LK), [`docs/hardware.md`](docs/hardware.md) (hardware and driver map) |

The kernel config is `arch/arm64/configs/xt2575_bringup.config`, a fragment
applied on top of `allnoconfig` (`mkimages.sh` does this). The board DT is
`arch/arm64/boot/dts/mediatek/mt6835-lenovo-sycamore.dts`.

## Status

| Works | |
|---|---|
| Boot | 8 CPUs with cpufreq and idle, clocks, pinctrl, power domains, IOMMU, thermal, watchdog, reboot (back into Linux; after a panic into fastboot, or optionally back into Linux) |
| Storage | UFS (root filesystem on `userdata`), microSD at SDR104 |
| PMIC | MT6377 over SPMI: regulators, power key, RTC with alarm wake, ADC, temperatures |
| Display | 1600x2560 panel on mediatek-drm with DSC, backlight, independent of the bootloader's setup |
| GPU | Mali through panfrost, with DVFS and cooling |
| Input | Himax HX83102J touchscreen, power and volume keys, hall sensors, BMA530 accelerometer (auto-rotation), vibrator |
| Audio | speakers, headphone jack with detection, built-in and headset microphones, through PipeWire |
| Power | battery gauge, charging (SC89601D), s2idle suspend |
| Wi-Fi | through MediaTek's **out-of-tree drivers** ([`connsys/`](connsys/)) |
| Bluetooth | BR/EDR and LE (keyboards, mice) through a new HCI driver on the same out-of-tree stack ([`connsys/`](connsys/)) |
| USB | device mode (serial console, network, mass storage) |
| Bootloader | optional U-Boot after LK: kernel, initramfs and DTB as files in `/boot` (extlinux), previous kernel, boot menu on the keys, `fastboot boot` ([docs/u-boot.md](docs/u-boot.md)) |

| In progress or not done | |
|---|---|
| USB-C and host mode | the WUSB3812 port controller runs under TCPM as a sink, and the charger draws the 1.5 A or 3 A a Type-C source advertises. USB Power Delivery does not work yet (5 V only). Host mode has only been run by hand (boost converter and role switch), not through the port controller |
| Not started | cameras, the 5G modem, ambient light and SAR sensors, the pen and keyboard accessories |

The series ends with seven commits marked `HACK (bring-up only, do not
upstream)`. These are debugging aids: opt-in kernel parameters, debugfs
access and extra logging. The LK escape and LK framebuffer drivers under
`drivers/soc/mediatek/` are also bring-up-only.

### Hardware variants

This was developed on one XT2575-4. Its panel is the BOE one, with a Himax
HX83102J touch controller. The stock software also supports Tianma, TCL and
other BOE panels, some with a Novatek NT36523N touch controller. Those
variants have no drivers here. On stock Android, `adb shell getevent -p`
lists `himax-touchscreen` on a unit like this one.

## Building and installing (at your own risk!)

1. **Kernel and boot images.** Check out the kernel branch, then run
   `LINUX=<tree> BUILD=<build dir> OUT=<out dir> ./mkimages.sh`. It needs
   clang/LLVM, `dtc`, `fdtoverlay`, `lz4` and `cpio`, plus `mkbootimg.py`,
   `mkdtboimg.py` and `avbtool.py` from AOSP. The variables are explained at
   the top of the script. A static aarch64 busybox (`BUSYBOX`) adds a shell
   to the ramdisk. You need it for the first install.
2. **Flash slot A** from fastboot: `boot_a`, `vendor_boot_a`, `dtbo_a` and
   `vbmeta_a`. The init in the ramdisk shows its log on the screen and on a
   USB serial port (`/dev/ttyACM*` on the host).
3. **Root filesystem.** Without `XTROOT`, init stays in its own shell and
   restarts into fastboot after 120 seconds (`hold <seconds>` extends that).
   In the shell, `sh` starts busybox ash. There, `ufs` loads the storage
   drivers and `ums $(part userdata)` exports the partition to the host over
   USB. Then on the host, `tools/rootfs-populate.sh` formats it and unpacks
   an Arch Linux ARM tarball into it. **This erases Android's user data.**
4. **Boot it.** Rebuild with `XTROOT=userdata` and flash again. Init then
   mounts `userdata` and hands over to systemd.
5. **Userspace.** Install the kernel modules, the UCM files and the Plasma
   session from `tools/tablet/plasma/`. For Wi-Fi and Bluetooth, follow
   [`connsys/README.md`](connsys/README.md).
6. **Optional: U-Boot.** With U-Boot in `boot_a`, kernels and device
   trees are installed as files in `/boot` instead of being flashed, and
   `fastboot boot` works. See [docs/u-boot.md](docs/u-boot.md).

[docs/booting.md](docs/booting.md) explains each step, and what to do when
the bootloader refuses an image.

### Files from the stock firmware (not included)

Some hardware needs files that only ship in the stock firmware. They aren't
included here, and some are unique to each device. Take them from your own
tablet's stock `vendor` partition:

| File | Used by | Where |
|---|---|---|
| `himax_boe_fw.bin` | touchscreen firmware, loaded at every power-up | `/vendor/firmware`, built into the ramdisk (`TOUCH_FW`) |
| `aw87xxx_acf.bin` | speaker amplifier register sequences | `/vendor/firmware`, built into the ramdisk (`AMP_FW`) |
| `WMT_SOC.cfg`, `wifi.cfg`, `txpowerctrl.cfg` | Wi-Fi configuration | `/vendor/firmware`, to `/lib/firmware` |
| Wi-Fi NVRAM record | MAC address and RF calibration (unique to each device) | `nvdata` partition, see [`connsys/README.md`](connsys/README.md) |

The Wi-Fi firmware itself is loaded by the bootloader.

## Upstreaming

**The goal is to upstream the SoC and board support after cleaning up the AI patches, which provide valuable hardware information**
and were written to be upstream-shaped to the best of our ability, then I will work my way gradually through the patches
in rough order or starting with subsystems I am more familiar with, reviewing/rewriting/polishing the patches as necessary,
then submitting to upstream.

**My policy is that no fully AI generated patches are sent upstream to save maintainers and reviewers from cognitive overload**,
this is not intended to be an extractive contribution project. Personally, I have a lot of fun learning about the kernel when
tidying up the patches. The tinkering/RE work that AI move mountains to help us do (work that would've otherwise taken months)
is invaluable, and AI can make anything work given time and tokens, but upstreaming individual patches requires care and coordination.
Remember that the receiving side are humans with limited time and spend their valuable time reviewing contributions;
it is only fair that we pay the same amount of care in providing such contributions.

`</end of rant>`

Planned:
- MT6835 clocks, power domains
- The rest of the SoC dtsi and board DTS

Submitted:
- SPMI RCS SID bank fix (applied for 7.5): https://lore.kernel.org/lkml/20261208-up-spmi-mtk-pmif-rcs-bank-v1-1-0ff46b780a18@gmail.com/
- Bosch BMA530/BMA580 accelerometer driver, v2: https://lore.kernel.org/r/20261214-b4-bma530-v2-0-b309a8948973@gmail.com
- MT6835 SoC dtsi and board, minimal, v1: https://lore.kernel.org/r/20261218-b4-mt6835-minimal-v1-0-3020a777e8e6@gmail.com
- MT6835 pinctrl, v1: https://lore.kernel.org/r/20261217-mt6835-pinctrl-v1-0-d20dbbb65f03@gmail.com
- mm8013 current sign fix, v1: https://lore.kernel.org/r/20261225-b4-mm8013-current-sign-v1-1-2755761a917b@gmail.com

Series from others included from the LKML into this work:
- https://lore.kernel.org/lkml/20260916110825.102631-1-angelogioacchino.delregno@collabora.com/
- https://lore.kernel.org/lkml/20261210103440.11083-1-angelogioacchino.delregno@collabora.com/

## Sources and credits beyond LKML

- MediaTek's MT6835 vendor drivers, from Motorola's GPL kernel release
  ([`MotorolaMobilityLLC/kernel-mtk`](https://github.com/MotorolaMobilityLLC/kernel-mtk),
  branch `android-16-release-w1weos36.48-22-3-3-4-7`). The clock and
  pinctrl tables were converted from them with the generators in `tools/`.
  Files derived from vendor code keep MediaTek's copyright lines.
- MediaTek's connectivity drivers, from Motorola's
  `vendor-mediatek-kernel_modules-connectivity-*` repositories (see
  [`connsys/`](connsys/)).
- Matt Cabrices ([@Mattcabrices](https://github.com/Mattcabrices)) tested
  this port on his tablet and contributed the USB PHY tuning that stops
  device-mode transfers from stalling, two CONNSYS fixes (the BTIF probe
  wait, wireless events before the interface is registered), and the idea
  of restarting into Linux after a panic to keep its log.
- Earlier work on this device:
  - [Mattcabrices/moto-pad-2026-arch-linux](https://github.com/Mattcabrices/moto-pad-2026-arch-linux):
    Arch Linux on the stock Android kernel;
  - the TWRP tree for `sycamore_row_5G`,
    [9cb14c1ec0/android_device_lenovo_sycamore_row_5G](https://github.com/9cb14c1ec0/android_device_lenovo_sycamore_row_5G).

## License

The kernel and CONNSYS patches are under the licenses of the files they
touch (each file's SPDX line). The ALSA UCM configuration in `ucm2/` is
BSD-3-Clause, like alsa-ucm-conf ([`ucm2/LICENSE`](ucm2/LICENSE)).
Everything else here is GPL-2.0-or-later unless a file says otherwise. See
[COPYING](COPYING).
