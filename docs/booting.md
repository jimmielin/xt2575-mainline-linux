# Booting mainline on the XT2575

The bootloader is Lenovo's build of MediaTek's LK, not Motorola's. It has
several requirements and failure modes that shape everything in
`mkimages.sh`. This page describes them as observed on one XT2575-4 running
stock firmware `ZUI_17.5.10.020`. Other firmware versions may differ.

## Before you start

- **The bootloader must be unlocked.** Unlocking isn't covered here. When
  unlocked, LK accepts images signed with any key (`vbmeta` signed with the
  AOSP test key works).
- **Slot A only.** Lenovo LK has no `fastboot boot`, so every test kernel is
  flashed to slot A. **Slot B cannot boot at all while the bootloader is
  unlocked.** When unlocked, LK's AVB code loads `boot`, `vendor_boot` and
  `init_boot` at their full partition size into a fixed 140 MiB pool. Slot A
  needs 64 + 64 + 8 MiB, which fits. Slot B needs 64 + 64 + 15 MiB, because
  `init_boot_b` is larger, so it doesn't fit, and LK halts. Don't
  `set_active b`.
- **Never flash the firmware package's `lk.img` over an unlocked LK.**
- Keep a copy of the stock firmware package for your exact build. It also
  holds the download agent needed for recovery (below).

## What LK needs from the images

| Image | What `mkimages.sh` puts there | Why |
|---|---|---|
| `boot_a` | kernel (`Image.lz4`), header v4, AVB hash footer | |
| `vendor_boot_a` | the DTB, the bring-up ramdisk, the vendor command line | LK reads the kernel DTB from here, not from `boot` |
| `dtbo_a` | a placeholder overlay that only sets `/chosen/xt2575,dtbo` | LK always applies `dtbo` to the kernel DTB and halts if that fails. The stock overlay needs labels a mainline DTB doesn't have |
| `vbmeta_a` | test-key `vbmeta` with hash descriptors for `boot`, `vendor_boot`, `dtbo` and `init_boot` | |
| `init_boot_a` | **left as it is** | LK requires a valid `init_boot` and appends its ramdisk after ours. `rdinit=/xt2575/init` makes ours run. Its hash goes into `vbmeta`, so `INIT_BOOT` must be the exact image on the partition. LineageOS's `init_boot` was used here; the stock one should behave the same but is untested |

The vendor command line must include `bootopt=64S3,32N2,64N2`. LK uses it to
decide how to enter the kernel.

LK halts (assert, then a boot loop) before the kernel runs if any of these
is missing from the kernel DTB:

| Requirement | Handled by |
|---|---|
| `mediatek,scp` and `mediatek,vcp` nodes with `status = "okay"` | `dtbo/sycamore-lk.dtso`, merged in by `mkimages.sh` with `fdtoverlay` |
| nodes named `emicen`, `emimpu` and `emiisu` (LK fills in their properties) | the same overlay |
| a `/product_region` node, for Lenovo's sales-region check (without it, LK powers the tablet off on battery; on USB power it restarts into its charging mode, which skips the check and still boots the kernel, hiding the problem) | the same overlay |
| `/chosen` and `/reserved-memory` (LK fills in the first and adds its carve-outs to the second; the `dtbo` placeholder targets `/chosen`) | the same overlay |
| the `vendor_boot` DTB section length minus 64 equals the DTB's `totalsize` exactly | `mkimages.sh` cuts `mkdtboimg`'s page padding |
| no `/reserved-memory` child overlapping LK's own carve-outs | LK's framebuffer is not described in the DT; `CONFIG_MTK_LK_FB_NOMAP` takes it out of the linear map instead |

The LK-only nodes are kept out of the kernel DT on purpose, so the board DTS
stays upstreamable.

LK also loads the CONNSYS (Wi-Fi/BT) firmware into DRAM when the DT has
`/soc/consys` and `/soc/wifi`. That's why the Wi-Fi driver needs no firmware
files.

## Getting back to fastboot

Once a mainline kernel is in `boot_a`, Android and its recovery are gone
from slot A: recovery also boots `boot_a`'s kernel. The kernel and the
bring-up init have escape hatches:

- **Restarts after a crash land in fastboot.** The driver
  `drivers/soc/mediatek/mtk-lk-escape.c` presets the watchdog's reboot-mode
  register to "bootloader". A panic, `sysrq-b` or `reboot bootloader`
  therefore ends in fastboot. LK only honours that register after an
  *orderly* reset (a hardware watchdog bite counts as abnormal), which is
  why the config makes failures panic.
- **A plain `reboot` comes back into Linux.** The driver tells an orderly
  restart apart through the reboot notifier.
- **Recovery mode** (`fastboot reboot recovery`, or Power + Vol Up + Vol
  Down): LK boots the same kernel in recovery mode, and the escape driver
  restarts straight into fastboot.
- **The ramdisk init** restarts into fastboot after `xthold=` seconds,
  unless it has handed over to a root filesystem.

A hard hang (bus lockup) gets past all of these. Hold Power for about 10 s
to reset. If LK itself loops (an image it rejects), use the preloader
recovery below.

## Preloader recovery (mtkclient)

The stock firmware package ships Lenovo's signed download agent
(`download_agent/DA_BR.bin` and `da.auth`). On this unit, SLA
authentication is disabled. [mtkclient](https://github.com/bkerler/mtkclient)
can therefore use the official DA through the preloader, with
`--loader DA_BR.bin --auth da.auth --stock`, to read and write any
partition. No exploit is involved and the bootloader stays unlocked.

- The preloader listens for a host for only a few seconds per boot. Start
  the tool first, then reset the tablet (hold Power about 10 s), or let a
  boot loop provide the window. `mtk/mtk-session.sh` retries until a
  command succeeds.
- With this DA, only one write per session works. Reset between writes.
  Several reads per session are fine.
- `boot_a`, `vendor_boot_a`, `init_boot_a` and `dtbo_a` are contiguous on
  flash (offset 0x37c00000, length 0x9000000). `mkimages.sh` therefore also
  writes `slotA-boot-range.img` for a single `wo 0x37c00000 0x9000000`
  write. `vbmeta_a` takes a second session.
- `r expdb` reads LK's own logs of failed boots. This is the way to see why
  LK halted.
- `udev/70-mtk-preloader.rules` gives your user access to the preloader's
  USB device and keeps ModemManager away from it.

## The bring-up ramdisk

`initramfs/init.c` is a freestanding init (no libc) built into
`vendor_boot`. It shows its log on the framebuffer console and over the USB
serial gadget, and offers a small command shell on that port (`help`). With
`XTROOT=<partition>` at build time, it waits 10 s for a `stay` command, then
mounts that GPT partition (ext4) and hands over to its `/sbin/init`. If that
hand-over hangs, the next boot stays in the ramdisk once.

Host helpers in `tools/`:

- `acm-capture.sh` records the console to `logs/`;
- `acm-login.sh` and `tc.sh` log in and run commands on the root
  filesystem's serial getty;
- `acm-stay.sh` keeps the next boot in the ramdisk;
- `flash-slot-a.sh` reboots a running tablet into fastboot and flashes a new
  image set.

## Going back to Android

This hasn't been tried with these images. To go back, flash the stock
`boot`, `vendor_boot`, `dtbo` and `vbmeta` images of your firmware build to
slot A. Android will then need a factory reset, since `userdata` holds an
ext4 file system.
