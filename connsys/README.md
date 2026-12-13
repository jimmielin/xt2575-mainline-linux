# CONNSYS (Wi-Fi) on mainline: out-of-tree MediaTek drivers

The MT6835's integrated connectivity subsystem (CONNSYS: Wi-Fi, BT, GPS, FM)
has no mainline driver. These patches port MediaTek's vendor drivers, as
Motorola publishes them under the GPL, to Linux 7.4 as out-of-tree modules.
Only Wi-Fi is brought up.

| Port directory | Source |
|---|---|
| `wmt/` | MotorolaMobilityLLC `vendor-mediatek-kernel_modules-connectivity-common`, tag `MMI-W1WEOS36.48-22-3-3-4-7` |
| `gen4m/` | `...-connectivity-wlan-core-gen4m`, same tag, without its `dvt/` directories |
| `wlan-adaptor/` | `...-connectivity-wlan-adaptor`, same tag |
| `btif/`, `connadp/` | `drivers/misc/mediatek/btif` and `drivers/misc/mediatek/connectivity/common` of MotorolaMobilityLLC `kernel-mtk`, branch `android-16-release-w1weos36.48-22-3-3-4-7` (`f607eef57fe9`) |

## Build

```sh
./fetch-base.sh ~/connsys-port        # fetch the sources, verify the base tree, apply patches/
BUILD=<kernel O= dir> ~/connsys-port/build.sh
```

`build.sh` needs a built `xt2575-mainline` kernel (its `O=` directory) and
produces `btif_drv.ko`, `wmt_drv.ko`, `wmt_chrdev_wifi.ko` and
`wlan_drv_gen4m_6835.ko`. The port also carries `tools/wmt-init.c`, a small
replacement for Android's closed `wmt_loader`/`wmt_launcher`.

## On the tablet

- Install the modules in `/lib/modules/$(uname -r)/extra/connsys/`, and
  `wmt-init` (built from `tools/wmt-init.c`) and
  `../tools/tablet/connsys/connsys-up.sh` in `/usr/local/bin/`. Then enable
  `../tools/tablet/connsys/connsys-wifi.service`.
- Copy `WMT_SOC.cfg`, `wifi.cfg` and `txpowerctrl.cfg` from the stock
  `/vendor/firmware` into `/lib/firmware`. These are configuration files,
  not code.
- Optional, for the factory MAC address and calibration: copy the stock Wi-Fi
  NVRAM record (`APCFG/APRDEB/WIFI` on the `nvdata` partition, 2050 bytes) to
  `/etc/connsys/wifi-nvram.bin`. Without it the driver uses defaults and a
  random MAC address. The record is unique to each device, so don't share it.

The Wi-Fi firmware needs no handling on Linux. When the kernel DT has
`/soc/consys` and `/soc/wifi`, the bootloader loads the `connsys_bt`
partition into DRAM itself.

Bluetooth (`/dev/stpbt`, which needs a BlueZ shim) and suspend support in
WMT/STP are not done. None of this is upstreamable: a mainline CONNSYS
driver would be a separate project.
