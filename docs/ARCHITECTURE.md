# How the menu works

## One slot, two kernel choices

A/B slots select a set of Android boot firmware and partitions. They do not limit a boot image to one possible operating-system entry point. This project builds a combined image containing the original Android kernel, a small entry wrapper, U-Boot, and a FIT payload holding the native Linux kernel and initramfs.

```text
Xiaomi boot firmware / ABL
          |
          v
Selected slot's combined boot image
          |
          v
ARM64 entry wrapper -> U-Boot menu
                         |       |
                     Android    Linux
                         |       |
               original kernel  native Linux kernel + initramfs
               original DTB     Linux DTB + Linux command line
               Android ramdisk  existing Linux root filesystem
```

The menu itself does not modify GPTs, UFS boot-LUN selection or slot flags. It contains no slot-switch feature. The other slot's contents are outside this build's scope.

## Entry wrapper

[`menu-entry.S`](../src/wrapper/menu-entry.S) redirects the Android kernel header's branch into the appended wrapper. On entry it restores the original branch and kernel size in RAM. It retains the original entry registers and stack for the Android fallback.

[`menu-prepare.c`](../src/wrapper/menu-prepare.c) checks the live Android handoff against the supplied reference, including identity, memory banks and firmware reservations. It verifies the planned regions and preserved Android ramdisk do not overlap. It then prepares a separate U-Boot control device tree. Rejected inputs return through the original Android entry; the wrapper does not attempt to repair device metadata.

Physical addresses are build inputs. The pipa port does not inherit sheng's load addresses or display buffer. [`layout.py`](../tools/layout.py) validates the requested regions before building, and the wrapper repeats important checks at runtime. These checks do not replace a hardware test.

## Android choice

[`pipa_android.c`](../src/pipa_menu/pipa_android.c) checks the restored original kernel against its stored SHA-256, retains the Android handoff data and starts that kernel after U-Boot's normal interrupt/cache/device teardown. Android uses the ramdisk and boot configuration prepared by Xiaomi's bootloader, including a ramdisk from `boot.img` where that input format supplies one.

The build tools preserve declared Android boot components when repacking supported input formats. Modifying a boot image does **not** preserve its original signature or make it verified by AVB. This project requires an already unlocked bootloader and does not change AVB policy.

This path is designed to preserve Android's firmware environment. It does not prove that DRM, secure keys, root, suspend or every Android driver works on pipa; those require real-device checks.

### The Android image is not inside the device tree

The original Android kernel bytes stay inside the combined `boot.img` and are loaded into RAM by Xiaomi’s bootloader. The wrapper adds **addresses and metadata**, not an image blob, under `/chosen` in U-Boot’s separate control tree:

| Property | Value |
| --- | --- |
| `pipa,android-image` | 64-bit RAM address of the original Android kernel |
| `pipa,android-image-bytes` | Original kernel length |
| `pipa,android-sha256` | Expected SHA-256 of the restored kernel |
| `pipa,android-fdt` | 64-bit RAM address of the preserved Android device tree |

Android’s own tree retains the bootloader’s ramdisk/bootconfig information. The control tree’s `linux,initrd-start/end` instead point to the embedded Linux FIT for U-Boot. On Android selection, `pipa_android.c` returns to the preserved Android tree, adding only diagnostic markers to a copy. A DT pointer never copies the kernel into the DT itself.

## Linux choice

[`pipa.env`](../configs/pipa.env) loads the Linux command line from the prepared device tree and boots the native FIT payload directly. The kernel, its initramfs and its device tree come from the tester's working Linux installation. Linux's `/init` mounts that installation's existing root filesystem.

There is no additional UEFI stage. The menu does not install Debian, create partitions or supply missing drivers. Updating a kernel means preparing its matching modules/initramfs/DTB and rebuilding the combined image, not merely renaming a file.

## Pipa-specific integration

The pinned upstream device tree describes an **1800 × 2880** portrait framebuffer and **PM8150** button/power hardware. The renderer fits its content to portrait or landscape screens. Volume Up/Down navigate the five choices; Power selects.

[`pipa-reboot-policy.h`](../src/pipa_menu/pipa-reboot-policy.h) resolves only the source-verified pipa PM8150 PON path for a bootloader restart request. The sheng PM8550 SDAM register is not used. [`pipa_power.c`](../src/pipa_menu/pipa_power.c) checks reads/writes and requests reset or power-off through PSCI. These actions remain hardware-untested.

The platform patch confines U-Boot relocation, heap and stack to a separately validated RAM arena. Initial bring-up leaves data caching and the MMU disabled instead of using a broad speculative mapping of Qualcomm memory. That conservative path may be slow and still needs hardware qualification.

## Privilege and virtualization

The wrapper does not elevate the ARM exception level or replace Qualcomm's secure firmware. It accepts only its implemented handoff states and keeps the existing privilege environment. Adding this menu does not grant EL2 access, enable KVM or disable TrustZone.
