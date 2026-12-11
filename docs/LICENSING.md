# Licenses and credits

The tools you run on the PC and the code that runs inside U-Boot have different licenses. Use this table when copying or redistributing files.

| Files | License |
| --- | --- |
| Build tools, Python tests, Makefile and project guides | GNU GPL version 3 only (`GPL-3.0-only`). [Full license](../LICENSE) |
| Project code linked into U-Boot, including `src/`, `configs/`, `patches/`, `assets/menu-art.h`, `assets/menu-render.h` and the QEMU test adapter `tests/qemu_esp_adapter.c` | GNU GPL version 2 or later (`GPL-2.0-or-later`). U-Boot contains GPLv2-only components, so combined builds need to be GPLv2-compatible. [GPLv2 text](../LICENSES/GPL-2.0.txt) · [Upstream U-Boot licensing](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/Licenses/README) |
| `vendor/libfdt/`, the library for reading device trees | Upstream offers `GPL-2.0-or-later` or `BSD-2-Clause`. Keep its source notices. [GPL](../vendor/libfdt/GPL) · [BSD](../vendor/libfdt/BSD-2-Clause) |

Keep the original credits with redistributed artwork. The Android head uses Simple Icons’ CC0 vector and Google’s Android robot artwork under CC BY 3.0. The flat Tux image derives from Larry Ewing’s penguin and the CC0 vector by Garrett LeSage and IFo Hancroft. Menu text was rendered from the Inter font by Rasmus Andersson. [Artwork sources](../assets/ARTWORK.txt) · [Full notices](../NOTICE)

The menu design comes from the sheng project. The pipa board support builds on U-Boot and device-tree work by Luka Panio and other upstream contributors. Firmware and kernels supplied separately by a tablet owner keep their own licenses. [Original sheng project](https://github.com/zkec/uboot-sheng) · [Upstream pipa device tree](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/dts/upstream/src/arm64/qcom/sm8250-xiaomi-pipa.dts)
