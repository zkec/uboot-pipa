# Xiaomi Pad 6 boot menu · ESP version

This version of the Android / Linux menu for the Xiaomi Pad 6 (`pipa`, Snapdragon 870) boots an AArch64 EFI loader from the internal **EFI System Partition (ESP)**. The `direct` branch retains the version with the Linux kernel and initramfs inside the boot image.

**Status:** cross-built and tested on a host. A physical pipa boot still needs verification. The repository distributes source and host tests.

<p align="center"><img src="assets/preview.png" width="360" alt="Android and Linux choices in the pipa boot menu"></p>

Use Volume Up/Down to select an entry and Power to confirm. Xiaomi’s bootloader first starts U-Boot from the current slot. The two OS choices keep that slot selected.

| Choice | Boot path |
| --- | --- |
| **Android** | Start the stock Android kernel with the live device tree and ramdisk Xiaomi’s bootloader prepared for this boot. |
| **Linux** | Find the single GPT ESP on internal UFS, load the EFI variables, and try the registered boot entries. If none can be loaded, try `/EFI/BOOT/BOOTAA64.EFI` on that ESP. GRUB or another AArch64 EFI loader can then start Linux. |

The Android boot image carries U-Boot, the stock Android kernel and the device-tree data needed for handoff. The Linux kernel, initramfs and boot configuration live on the storage used by your EFI loader. Updating those files does not require rebuilding this menu.

U-Boot stores ordinary EFI variables in `/ubootefi.var` on the ESP. To keep boot-order changes made from **Linux** across a restart, use the included sync helper after editing them. [EFI variables and Linux instructions](docs/ESP-VARIABLES.md)

## Start here

1. Read [requirements](docs/REQUIREMENTS.md).
2. Build and run the [host-only development checks](docs/DEVELOPMENT.md).
3. Review [what remains untested](docs/LIMITATIONS.md).
4. With a real tablet available, follow the [bring-up checklist](docs/BRINGUP.md) before considering any temporary boot.

From a Linux checkout containing the `esp` branch:

```sh
cd uboot-pipa
git switch esp
# Install the dependencies listed in docs/REQUIREMENTS.md first.
python3 -m venv .venv
.venv/bin/pip install -r requirements-test.txt
make test
python3 tools/build_uboot.py --jobs 4
make synthetic-check
```

**The synthetic check creates fake kernels and device data for the emulator. Never boot or flash its output on a tablet.** The host checks use the same entry and packaging code as the private-device build.

Host validation is recorded in [VALIDATION.md](docs/VALIDATION.md). The first tablet test is a temporary boot with verified recovery copies.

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
