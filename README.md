# Xiaomi Pad 6 boot menu

A Volume/Power-controlled **Android / Linux** boot menu for **Xiaomi Pad 6 (`pipa`, Snapdragon 870 / SM8250 family)**, adapted from [uboot-sheng](https://github.com/zkec/uboot-sheng).

**Hardware status.** Both variants have been tested on a build computer. Booting on a physical Xiaomi Pad 6 still needs verification. The repository provides source and host tests.

## Choose a branch

Both versions offer the same Android/Linux menu. Selecting Android starts the stock Android kernel with the device tree and ramdisk supplied by Xiaomi’s bootloader. Both choices keep the current A/B slot. The branches differ in how they start Linux.

| Branch | Where Linux boots from | When you update Linux |
| --- | --- | --- |
| [**`direct`**](https://github.com/zkec/uboot-pipa/tree/direct) | U-Boot starts the native kernel and initramfs bundled in `boot.img`. This path needs no EFI System Partition. | Rebuild the menu image when the kernel or initramfs changes. |
| [**`esp`**](https://github.com/zkec/uboot-pipa/tree/esp) | U-Boot finds the single FAT EFI System Partition (ESP) on internal storage and starts an ARM64 EFI loader such as GRUB. | Update the kernel, initramfs and configuration used by your EFI loader independently of the menu image. |

The default branch (`main`) currently contains the `direct` version. The build instructions below are for that version. For an EFI setup, follow the [ESP build instructions](https://github.com/zkec/uboot-pipa/blob/esp/docs/DEVELOPMENT.md).

<p align="center"><img src="assets/preview.png" width="360" alt="Portrait boot menu with Android and Linux cards, Restart, Bootloader and Power off"></p>

Use Volume Up/Down to choose an entry and Power to confirm. The menu also offers Restart, Bootloader and Power off.

## How both systems use one slot

Xiaomi’s Android bootloader (ABL) loads U-Boot directly from the kernel field of the selected slot’s `boot.img`. ABL supplies the merged Android device tree in ARM64 register `x0` and prepares the Android ramdisk using the matching boot partitions. The menu keeps that live handoff in memory.

- **Android** starts the original Android kernel with ABL’s device tree and assembled ramdisk, including that boot’s slot information.
- **Linux** starts the native kernel and initramfs with a Linux device tree and command line, then mounts the existing Linux installation.

The builder takes the owner’s stock `boot.img`, Android handoff capture, Linux files and RAM plan. Xiaomi’s bootloader continues to use the original `vendor_boot` and `dtbo` partitions.

Choosing an OS does **not** select another A/B slot. There is no slot-switch command in this port. See [the architecture](docs/ARCHITECTURE.md) for the source paths and handoff details.

## Build the direct version

1. Read [requirements](docs/REQUIREMENTS.md).
2. Build and run the [host-only development checks](docs/DEVELOPMENT.md).
3. Review [what remains untested](docs/LIMITATIONS.md).
4. With a real tablet available, follow the [bring-up checklist](docs/BRINGUP.md) before considering any temporary boot.

To start on a Linux build computer:

```sh
git clone --branch direct https://github.com/zkec/uboot-pipa.git
cd uboot-pipa
# Install the dependencies listed in docs/REQUIREMENTS.md first.
python3 -m venv .venv
.venv/bin/pip install -r requirements-test.txt
make test
python3 tools/build_uboot.py --jobs 4
make synthetic-check
```

**The synthetic check creates fake kernels and device data for the emulator. Never boot or flash its output on a tablet.** The host checks use the same entry and packaging code as the private-device build.

Host validation is recorded in [VALIDATION.md](docs/VALIDATION.md). It is separate from the hardware qualification still required.

## Repository layout

| Path | Purpose |
| --- | --- |
| `src/pipa_menu/` | Direct ARM64 entry, RAM and device-tree checks, menu and OS handoffs |
| `configs/`, `patches/` | Pinned U-Boot configuration and pipa-specific integration |
| `assets/` | Shared renderer, Android/Tux artwork and host-generated preview |
| `tools/` | Host build, input inspection, tests and source packaging |
| `tests/` | Synthetic format, memory-layout and framebuffer checks |
| `vendor/libfdt/` | libfdt with its original license notices |
| `private/`, `.build/`, `dist/` | Ignored private inputs, build output and source releases |

No Android firmware, Linux root filesystem, private captures, keys or ready-to-flash image is distributed here.

## Credits and licenses

The independent tooling and documentation use **GPL-3.0-only**. Code linked into U-Boot remains **GPL-2.0-compatible**. Third-party code and artwork retain their own notices. See [LICENSE](LICENSE), [NOTICE](NOTICE) and [licensing scope](docs/LICENSING.md).

This port uses upstream U-Boot's pipa/SM8250 support and the existing sheng menu design. Device-tree and Linux work by Luka Panio and the other upstream contributors makes this starting point possible. See [primary source references](docs/DEVELOPMENT.md#source-references).
