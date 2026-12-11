# How the menu works

## From Xiaomi’s bootloader to the menu

Xiaomi’s Android bootloader (ABL) selects the A/B slot and loads its boot components. The kernel field of the candidate `boot.img` starts with U-Boot’s ARM64 Image header and reset branch. The stock Android kernel is a separate payload in the same image. Its entry instructions stay exactly as supplied.

```text
ABL selects a slot, prepares the Android DT and ramdisk
  └─ enters U-Boot directly, x0 = address of the live Android DT
       ├─ Android → stock kernel + ABL’s original DT and ramdisk
       └─ Linux   → internal UFS → GPT/FAT ESP → AArch64 EFI loader → Linux
```

Both menu choices use the slot ABL already selected. The Android payload is already in RAM when the menu starts. U-Boot accesses UFS for the EFI choice. ABL selects the slot and applies the Android overlays.

## What happens to the device tree in x0?

ABL selects and applies the Android board overlays before handing off. U-Boot saves the address from `x0` as it starts. Its own control tree describes the hardware it needs for the menu. The incoming Android tree occupies separate memory and remains protected alongside the assembled Android ramdisk. The build-time capture is a reference for checking that the live board and memory map match; Android always receives the tree from the current boot. [Upstream ARM64 entry code](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/arch/arm/lib/save_prev_bl_data.c) · [ARM64 boot protocol](https://docs.kernel.org/arch/arm64/booting.html)

The packager keeps U-Boot’s reset branch in the first bytes of the kernel field. In the decoded Image, a directory at offset `0x300000` identifies the control tree, reference tree and original Android kernel by offset and length. This leaves room for U-Boot’s early stack and BSS. The outer ARM64 header declares the complete bundle size and uses the stock kernel’s load offset. Raw and gzip stock images retain their respective outer storage format. [Image builder](../tools/build_menu.py)

U-Boot’s [early entry guard](../src/pipa_menu/pipa_entry.S) runs before its initial stack is used. The Qualcomm board setup then [checks the payload directory and ABL handoff](../src/pipa_menu/pipa_direct.c) and prepares the control tree.

The private builder uses the RAM layout supplied for the device. It checks the Android load address, firmware reservations, destinations for the working trees, and U-Boot’s relocation arena. The firmware checks the incoming layout again. A handoff that fails those checks must stop before either kernel runs. [Host layout validation](../tools/layout.py)

## Android choice

U-Boot first relocates into its own memory arena. Selecting Android verifies the stored stock kernel and places it back at its intended physical load address. U-Boot then hands control to that kernel with the original Android tree in `x0`. The Android command line, slot metadata, vendor overlays and ramdisk addresses remain the values supplied for this boot. The menu adds no diagnostic properties to that tree. [Android handoff](../src/pipa_menu/pipa_android.c)

The builder preserves the original Android ramdisk in the outer boot image. This lets ABL assemble it with the matching vendor ramdisk as usual. Android’s kernel and the ramdisk bytes are separate from the device tree. Only the kernel field of the boot image is repurposed, with the associated header sizes and checksums updated as required by its format. An existing signature cannot authenticate the rebuilt image. [Android vendor boot layout](https://source.android.com/docs/core/architecture/partitions/vendor-boot-partitions)

## Linux choice

Selecting Linux runs `pipa_esp`. It enumerates UFS through the SCSI block layer, looks for a single partition with the GPT ESP type GUID, and checks that its FAT filesystem is readable. This permits different UFS LUNs and partition numbers. Missing or ambiguous media returns control to the menu. [ESP command](../src/pipa_menu/pipa_esp.c)

U-Boot binds its EFI variable file to the selected partition. The boot manager tries a one-shot `BootNext` entry, then `BootOrder`. If it cannot load an entry, it loads the AArch64 default file from this partition using its full EFI device path. A loader that has already started may return to the menu. U-Boot gives the loader an OS copy of the pipa board tree, with its private properties and Android boot arguments removed. [Variable storage](ESP-VARIABLES.md)

The EFI allocator excludes firmware reservations and the live Android buffers so an EFI application can return and the user can still select Android. [EFI memory map](../src/pipa_menu/pipa_esp_memory.c)

## Pipa-specific integration

The pinned upstream device tree describes an **1800 × 2880** portrait framebuffer and **PM8150** button/power hardware. The renderer fits its content to portrait or landscape screens. Volume Up/Down navigate the five choices; Power selects.

[`pipa-reboot-policy.h`](../src/pipa_menu/pipa-reboot-policy.h) resolves only the source-verified pipa PM8150 PON path for a bootloader restart request. The sheng PM8550 SDAM register is not used. [`pipa_power.c`](../src/pipa_menu/pipa_power.c) checks reads/writes and requests reset or power-off through PSCI. These actions remain hardware-untested.

The platform patch confines U-Boot relocation, heap and stack to a separately validated RAM arena. The ABL entry guard checks the initial CPU state. AArch64 EFI requires an identity map and enabled instruction and data caches when it calls a loader. The ESP version builds that map for the board, keeping firmware carveouts out of normal cacheable RAM. [UEFI AArch64 boot services requirements](https://uefi.org/specs/UEFI/2.11/02_Overview.html#aarch64-platforms)

## Privilege and virtualization

The menu runs at the exception level provided by ABL and leaves Qualcomm’s secure firmware in charge. It provides no EL2 or KVM enablement.
