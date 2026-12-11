# Licensing scope

The independent project tooling, tests and documentation use **GNU GPL version 3 only**, SPDX `GPL-3.0-only`. The full text is in [LICENSE](../LICENSE).

This is a mixed-license boot project. The root license does not replace third-party permissions or make the complete boot image GPLv3-only.

| Component | License |
| --- | --- |
| `tools/`, Python tests, root Makefile and project documentation | GPL-3.0-only |
| `src/`, `configs/`, `patches/`, `tests/qemu_esp_adapter.c`, `assets/menu-art.h`, `assets/menu-render.h` | GPL-2.0-or-later, preserving U-Boot runtime compatibility |
| `vendor/libfdt/` | Its original dual GPL/BSD terms and notices |
| Icons and artwork | Their original licenses and attribution in [NOTICE](../NOTICE) and [ARTWORK.txt](../assets/ARTWORK.txt) |

U-Boot includes GPLv2-only components. Code combined into its runtime therefore remains GPLv2-compatible. Separate GPLv3 host tools do not relicense the binaries or device images they process. The full GPLv2 text is retained in [LICENSES/GPL-2.0.txt](../LICENSES/GPL-2.0.txt).

Retain the upstream copyright and attribution notices when redistributing this port. No Android firmware or Linux kernel binary is included in the source package.

Primary references:

- [Pinned U-Boot licensing notes](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/Licenses/README)
- [GNU GPLv2/GPLv3 compatibility explanation](https://www.gnu.org/licenses/gpl-faq.html#v2v3Compatibility)
- [GNU GPLv3 text](https://www.gnu.org/licenses/gpl-3.0.html)
