# Requirements

## Building and testing without a tablet

Use a Linux computer with Python **3.10 or newer**, a C compiler, an ARM64 cross compiler, Clang/LLVM, and several gigabytes of free space. The host can be x86-64 or ARM64. The first U-Boot checkout requires network access.

For a Debian/Ubuntu build computer:

```sh
sudo apt update
sudo apt install git build-essential bc bison flex \
  libssl-dev libgnutls28-dev python3 python3-venv python3-dev \
  python3-pyelftools swig gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu \
  clang lld llvm device-tree-compiler xxd

python3 -m venv .venv
.venv/bin/pip install -r requirements-test.txt
```

The host tests use Unicorn to execute ARM64 instructions from the built candidate. A real pipa is needed to verify how Xiaomi’s firmware loads it and to exercise the display, buttons and operating systems. U-Boot's host `mkimage` and `dtc` tools are built with the pinned U-Boot source.

Optional artwork regeneration uses Pillow, `rsvg-convert` and a font. The checked-in artwork already builds without these packages. The preview program writes PPM images using only a host C compiler.

## Before eventual hardware bring-up

A prospective tester needs:

- **Xiaomi Pad 6, codename `pipa`**, with an already unlocked bootloader. Pad 6S Pro (`sheng`), Pad 6 Pro and other Xiaomi tablets are different targets.
- A known-working Android installation and exact, unwrapped Android `boot.img` from its currently installed firmware/root setup. Matching companion partitions must remain in place.
- A known-working **native ARM64 Linux** installation for that same tablet, plus its kernel, device tree, initramfs and command line. The root filesystem must already contain the matching kernel modules and device firmware.
- The **live Android bootloader handoff device tree** and a reviewed memory-layout plan from that same tablet and firmware. A generic source DTS or a capture from sheng is not a substitute.
- Verified original boot/recovery backups, a working way back to Xiaomi fastboot, a reliable USB cable and an external Linux computer for initial diagnosis.

The stock Android DTB, partition sizes and free RAM layout have not been collected from a pipa tablet by this project. No sample physical addresses are qualified for real use. See [bring-up](BRINGUP.md).

## Supported input boundary

The parsers accept only the boot-image, kernel and initramfs layouts explicitly handled in `tools/formats.py`. Unsupported compression, ambiguous extra payloads, signatures or layouts are rejected rather than silently discarded. A source image already containing another selector is not an original Android input.

The Linux input directory contains:

```text
Image.gz       native ARM64 Linux kernel
linux.dtb      matching xiaomi,pipa device tree
initramfs.gz   matching gzip or uncompressed newc initramfs with /init
cmdline.txt    the known-working native Linux command line
```

A compatible native v0 Linux boot image can be split with `tools/extract_linux.py`; other layouts need explicit component inputs. Extracting files does not install a kernel or its modules.

The combined payload must fit both the actual boot partition capacity and the reviewed RAM regions. Passing those bounds is necessary, but does not establish that Xiaomi's bootloader will accept the modified image.
