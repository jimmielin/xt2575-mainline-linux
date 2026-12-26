# XT2575 hardware and driver map

The board DT is `arch/arm64/boot/dts/mediatek/mt6835-lenovo-sycamore.dts`, on
top of `mt6835.dtsi`. In the tables, "new" means a driver or SoC support added
by this series, and "mainline" means an existing driver, possibly with small
changes.

## SoC

MediaTek MT6835 (marketed as Dimensity 6300; the stock DT calls it MT8755):
2x Cortex-A76 + 6x Cortex-A55, Mali-G57 MC2. This unit has 8 GB of RAM and 128 GB of UFS storage.

| Block | Driver |
|---|---|
| clocks | new `clk-mt6835*` (tables converted from the vendor driver by `tools/gen-mt6835-clk.py`) |
| pinctrl and EINT | new `pinctrl-mt6835` (`tools/gen-mt6835-pinctrl.py`). EINTs without a pin (for example the SPMI interrupt, EINT 209) are virtual pins 193–212 |
| power domains | mainline `mtk-pm-domains` with MT6835 data, an EMI bus-protection type, and a cap to power-cycle a domain at probe (used for the display domain) |
| SPMI | mainline `spmi-mtk-pmif` with MT6835 data (`spmi_ver = 2`, MT8195 layout) |
| CPU frequency, idle | mainline `mediatek-cpufreq-hw`, PSCI idle. TF-A refuses CPU idle for the first 40 s after power-on |
| thermal | mainline LVTS with MT6835 data |
| watchdog | mainline `mtk_wdt`. The bootloader leaves it running |
| USB | mainline MTU3 (dual role) with xHCI and the T-PHY. This SoC has no VBUS input to the controller (`mediatek,force-vbus`) |
| UFS | mainline `ufs-mediatek` |
| microSD | mainline `mtk-sd` at SDR104. GPIO 14 senses the tray, not the card |
| display | mainline `mediatek-drm` with MT6835 data: OVL, RDMA, a relay-mode C3D, DSC 1.1, DSI. Builds on AngeloGioacchino Del Regno's DSC series |
| multimedia IOMMU and SMI | mainline `mtk_iommu` and `mtk-smi` with MT6835 data |
| GPU | mainline `panfrost` with MT6835 data. The supply comes from the MT6319, and DVFS runs on the GPU PLL |
| audio front end | new `mt6835-afe` (derived from MT8192's) and a machine driver |

## PMICs

| Chip | Bus | Driver |
|---|---|---|
| MT6377 (main PMIC) | SPMI | new MFD core, regulators, codec (with headset detection), efuse; mainline `mt6359-auxadc`, `mtk-pmic-keys` and `rtc-mt6397` with MT6377 support |
| MT6319 (buck converters) | SPMI | mainline `mt6315-regulator`. Only `vbuck3`, the GPU supply, is described; the others feed the modem |
| MT6685 (RTC and clock buffer) | | not described. The RTC in use is the MT6377's |

Never write MT6377 register 0xa10 (STRUP_CON12): it triggers a hardware
long-press reset.

## Board

| Part | Bus and address | Driver |
|---|---|---|
| Panel: BOE 1600x2560, 90 Hz, DSC, mounted rotated 180° | DSI0 | mainline `panel-himax-hx83102`, new panel entry |
| LCD bias: TPS65132-compatible | i2c3 0x3e | mainline `tps65132-regulator`, the panel's supplies. Don't write it by hand |
| Backlight | PWM | mainline `pwm-backlight` |
| Touch: Himax HX83102J (no flash: the driver downloads its firmware at every power-up) | SPI3 | new zero-flash SPI driver; needs `himax_boe_fw.bin` from the stock vendor partition |
| Fuel gauge: Mitsumi MM8013 | i2c3 0x55 | mainline `mm8013` (battery ID 103 accepted) |
| Charger: SouthChip SC89601D (BQ25601-compatible) | i2c3 0x6b | mainline `bq256xx` with an SC89601D entry and an OTG VBUS regulator. Charging is limited to 4.52 V and 1.4 A. The input current limit comes from the charger's own detection on D+/D- (500 mA on a computer's port), unless the Type-C source advertises 1.5 A or 3 A on CC: then the driver uses that |
| Second SC89601D (parallel fast charging) | i2c0 0x6b | left undescribed on purpose |
| Speaker amplifiers: 4x Awinic AW87391 | i2c6 0x58–0x5b | mainline `aw87390`. Needs `aw87xxx_acf.bin` from the stock vendor partition |
| Type-C port controller: WillSemi WUSB3812 (TCPCI 2.0) | i2c7 0x20 | new `tcpci_wusb3812` glue, under TCPM, built in, as a sink and USB device only. It tells the charger what current the source advertises. USB PD is disabled: nothing is received on CC yet |
| Accelerometer: Bosch BMA530-family (chip ID 0xc0) | i2c9 0x18 | new `bma530` IIO driver |
| Hall sensors | GPIO | `gpio-keys` (`SW_LID`, `SW_MACHINE_COVER`). Not tested with a folio cover: there is none here, so fixes for cover handling have to come as patches. A closed cover reads as a closed lid, and systemd then suspends the tablet; `HandleLidSwitch=ignore` in `logind.conf` turns that off |
| Vibrator | GPIO 170 | `gpio-vibrator` |
| Wi-Fi/BT: CONNSYS with an MT6631 RF die | SoC | out-of-tree vendor drivers, see `connsys/` |
| Ambient light: SIP1221 | | not supported (no register documentation) |
| SAR: Semtech SX9331 | | not supported (its configuration lives in encrypted SCP firmware) |
| Cameras, 5G modem | | not supported |

On the stock firmware, i2c1 and i2c9 belong to the SCP (a sensor
coprocessor). Nothing starts the SCP here, so the DT gives their pins to
the application processor's I2C controllers.

## Things the bootloader leaves behind

- LK's framebuffer at 0xfcf2b000. `mtk-lk-fb` keeps it out of the linear map
  and clears LK's last screen.
- A running TOPRGU watchdog.
- The display larbs: LK leaves them untranslated. After the display power
  domain is power-cycled, they translate through the IOMMU (controlled by
  the secure world). The power-domain driver therefore power-cycles the
  display domain at probe, and the display always uses translated DMA. That
  is what makes the display independent of LK.
