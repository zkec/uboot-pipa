# PC tests and source guide

Build the menu using the steps in the [README](../README.md). Run the commands below on the Linux computer, from the folder that contains the Makefile. You can leave the tablet disconnected for every test on this page.

## Check the build

| Command | What to look for |
| --- | --- |
| `make test` | The image-format, memory-layout and menu tests finish with `OK`. |
| `make build` | The compiler produces `.build/u-boot-esp/u-boot-nodtb.bin`. This is the U-Boot part of a future boot image. |
| `make synthetic-check` | The test creates fake device files and runs the built ARM64 code in the Unicorn emulator. `.build/esp-synthetic-menu/qa.json` lists the results. |
| `make preview` | Open `.build/preview/menu.ppm` to see the menu artwork. |

**Keep synthetic images on the computer.** They contain fake kernels. To repeat the check without overwriting the first result, give it two fresh folders.

```sh
make synthetic-check FIXTURE_DIR=.build/inputs-2 SYNTHETIC_OUT=.build/test-2
```

The ARM64 checks exercise the handoff to Android, how the menu finds the ESP, and which parts of memory it makes available to EFI. They also exercise clock and memory-management code with simulated hardware. Xiaomi’s bootloader, physical internal storage, screen, buttons and startup of both operating systems still need testing on a real pipa. [Tablet guide](TABLET.md)

## Run real ARM64 GRUB in QEMU

QEMU runs a virtual ARM64 computer on your PC. This optional test boots GRUB twice from a disposable disk image. The first boot uses `/EFI/BOOT/BOOTAA64.EFI`. The second boot uses a saved entry pointing at a different copy of GRUB. This tests the same EFI boot function used by pipa, with QEMU providing the disk and device tree.

After `make build`, install these additional tools on Debian or Ubuntu.

```sh
sudo apt install qemu-system-arm fdisk dosfstools mtools grub-common
```

You also need the **ARM64 EFI modules matching your installed version of `grub-common`**. On an ARM64 Debian PC they are available in `grub-efi-arm64-bin`. If `/usr/lib/grub/arm64-efi/modinfo.sh` exists, run the test directly.

```sh
python3 tools/test_esp_qemu.py --jobs 4
```

On an x86-64 PC that lacks these modules, run `dpkg-query -W grub-common` to find the package version. Download the matching `grub-efi-arm64-bin` package for ARM64 from your distribution into the existing `.build/` folder. With one matching package there, extract it and pass its module directory to the test. [Debian package information](https://packages.debian.org/trixie/grub-efi-arm64-bin)

```sh
dpkg-deb -x .build/grub-efi-arm64-bin_*_arm64.deb .build/grub-modules
python3 tools/test_esp_qemu.py --jobs 4 \
  --grub-modules "$PWD/.build/grub-modules/usr/lib/grub/arm64-efi"
```

Success ends with `PASS fallback GRUB and persistent Boot0007 in a fresh AArch64 QEMU process`. See the [EFI variable guide](ESP-VARIABLES.md) to test saving a change made by Linux.

## Find the code

| If you want to understand… | Start here |
| --- | --- |
| Which upstream code the compiler uses | [Build script](../tools/build_uboot.py) and [upstream pipa board description](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/dts/upstream/src/arm64/qcom/sm8250-xiaomi-pipa.dts) |
| How the PC puts the menu and the Android kernel into one image | [Image builder](../tools/build_menu.py) |
| How U-Boot receives the current Android device tree and checks it against the reference | [ARM64 entry](../src/pipa_menu/pipa_entry.S) and [handoff checks](../src/pipa_menu/pipa_direct.c) |
| What runs when you press Power on a choice | [Menu](../src/pipa_menu/pipa_menu.c), [Android handoff](../src/pipa_menu/pipa_android.c) and [ESP boot](../src/pipa_menu/pipa_esp.c) |

The build pins U-Boot `v2026.10` at `5508406582f6f7120dce0c4b3059819a41788db2`. `.build/u-boot-esp/build-manifest.json` records the inputs and firmware hash. If you already have that revision in a local Git checkout, you can use its objects for the build.

```sh
python3 tools/build_uboot.py --source /path/to/your/u-boot --jobs 4
```

## Make a ZIP to share

```sh
make public-check
make source-release
```

Share `dist/uboot-pipa-esp-source.zip` if you want to send the source. Private captures, test images and compiled firmware stay outside that archive.
