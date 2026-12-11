# Xiaomi Pad 6 boot menu — direct

Choose **Android** or **Linux** when the Xiaomi Pad 6 (codename `pipa`) turns on. Volume Up and Down move the selection. Power starts it. Both systems use the current Android boot slot.

This is the **direct version**, also used on the default branch. Choose it to put the Linux kernel and its startup files inside the menu image. Updating that kernel means building a new menu image. The ESP version loads GRUB or another EFI loader from internal storage. [Direct branch](https://github.com/zkec/uboot-pipa/tree/direct) · [ESP branch](https://github.com/zkec/uboot-pipa/tree/esp)

You can build the menu and test it on a computer. Both branches still need a first test on a physical Pad 6. There is no universal image to download and flash.

<p align="center"><img src="assets/preview.png" width="280" alt="Boot menu with Android and Linux choices"></p>

## 1. Install the tools on your computer

Use a Debian or Ubuntu Linux computer, Python 3.10 or newer, internet access and several GB of free space. The tablet can stay disconnected through step 3. Open a Bash terminal on the **computer** and run each block in order.

```sh
sudo apt update
sudo apt install git build-essential bc bison flex \
  libssl-dev libgnutls28-dev python3 python3-venv python3-dev \
  python3-pyelftools swig gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu \
  clang lld llvm device-tree-compiler xxd adb fastboot
```

## 2. Download and build the menu

```sh
git clone --branch direct https://github.com/zkec/uboot-pipa.git uboot-pipa-direct
cd uboot-pipa-direct
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
make build JOBS=4
```

`make build` downloads the pinned U-Boot source and compiles it for the tablet’s ARM64 processor. When it finishes, the menu program is at `.build/u-boot/u-boot-nodtb.bin`. Fastboot needs the `selector.img` made in step 4.

## 3. Check the build with the tablet disconnected

```sh
make test
make synthetic-check
```

The second command packages fake inputs and tests the compiled code in an emulator. Look for `PASS` at the end. **Never boot `.build/synthetic-menu/selector.img` on a tablet.** It contains a fake kernel. For another run, use fresh output directories as described in the [developer notes](docs/DEVELOPMENT.md).

## 4. Make an image for your own Pad 6

**Does U-Boot get the Android device tree automatically?** Yes, at startup. Xiaomi’s bootloader hands U-Boot a DTB, a file describing the hardware and memory for this boot. If you pick Android, its kernel receives that same live tree.

The packaging tool also needs a copy from a previous Android boot on **this tablet**. It uses the copy to check where it can place the menu and to compare the board and reserved memory at startup. There is a second DTB for U-Boot and Linux. Steps 1–3 work without collecting any files from Android.

Start the [tablet guide](docs/TABLET.md) to collect the Android boot image, the Android DTB, the working Linux kernel (`Image.gz`), startup files (`initramfs.gz`), board device tree (`linux.dtb`) and boot arguments (`cmdline.txt`) under `private/linux/`, and the RAM plan. It explains how to measure `BOOT_CAPACITY` and what to do if a file is missing. Fixed addresses from the emulator or from a Pad 6S Pro (`sheng`) can point to occupied memory on `pipa`.

The packaging step from the tablet guide is repeated here for reference. Run it **once**, from the same checkout, with `BOOT_CAPACITY` set to the measured partition size in bytes. Use a new output directory for each build.

```sh
python3 tools/build_menu.py \
  --android private/android-boot.img --android-dtb private/android-handoff.dtb \
  --linux private/linux --layout private/layout.json \
  --boot-capacity "${BOOT_CAPACITY:?Set BOOT_CAPACITY using the tablet guide}" \
  --output .build/pipa-candidate
.venv/bin/python tools/verify_arm64.py --directory .build/pipa-candidate
(cd .build/pipa-candidate && sha256sum -c selector.img.sha256)
```

## 5. Try it once, then decide about installation

The [tablet guide](docs/TABLET.md) walks through identifying the tablet in bootloader fastboot and running `fastboot boot .build/pipa-candidate/selector.img`. This loads your menu image into RAM for one boot. Selecting Linux starts the kernel with its usual root filesystem. Linux and Android can both write to storage when they start. Use the computer-only test above if the tablet must receive zero writes.

A **permanent install** replaces the boot partition for one slot. Read [installation and restoring the original boot image](docs/INSTALL.md) before attempting that separate operation. It explains the backup, what a temporary test proves, and the limits of the current port.

[Developer notes and test results](docs/DEVELOPMENT.md) · [Licensing and credits](docs/LICENSING.md)
