# Real-device bring-up

This is a development checklist, **not an installation guide**. The repository currently has no qualified pipa image, flashing script or slot-switch procedure.

## 1. Establish the working baseline

Record the tablet's codename, firmware build, RAM size, currently selected slot, native Linux kernel release and root-filesystem identity. Verify that Android and native Linux already boot independently. Save original boot images and relevant companion metadata in private backups outside the tablet.

Linux must have matching modules and firmware for the kernel your EFI loader will start. Preserve a known-working recovery route throughout the experiment.

## 2. Collect the exact inputs

The builder requires an unwrapped Android boot image from that device, its actual ABL handoff DTB, and the pipa board DTB with its UFS controller, clocks and PHY. A DTB from Linux describes Linux hardware support; it is not the same as Android's bootloader-patched DTB. Captures may contain identifiers and should stay under the ignored `private/` directory.

Use the read-only inspection tools to understand the input format and memory maps. They do not authorize an image for installation or invent a physical memory layout.

For local input inspection on the build computer:

```sh
python3 tools/inspect_inputs.py \
  --android private/android-boot.img \
  --android-dtb private/android-handoff.dtb \
  --linux-dtb private/linux/linux.dtb \
  --output private/input-report.json
```

It checks each input separately and omits serial properties and boot arguments from the report. A successful format check does not qualify a RAM plan.

On a future tester’s already-working native pipa Linux, an optional read-only inventory is:

```sh
python3 tools/collect_device.py --output /tmp/pipa-native-inventory
```

Use `sudo` only if the collector reports that `/sys/firmware/fdt` is inaccessible. It reads sysfs/proc and writes a new private directory. It does not read firmware partitions or write boot storage. **Its `native-live.dtb` is a Linux runtime tree, not the required Android ABL handoff tree.** Keep that capture private.

## 3. Review a memory plan

`tools/layout.py` accepts a schema-2 JSON object with these fields. Addresses may be integers or hexadecimal strings.

| Field | Meaning |
| --- | --- |
| `schema` | `2` |
| `device` | `"pipa"` |
| `android_load` | Actual destination where ABL loads the direct-entry ARM64 image |
| `control_dtb` | Separate destination for U-Boot's control DTB |
| `linux_dtb` | Separate destination for the Linux handoff DTB |
| `uboot_arena_start` | Beginning of an isolated U-Boot relocation/heap/stack arena |
| `uboot_arena_size` | Size of that arena |

There is deliberately no real-device example address set. Determine addresses from the same tablet's handoff and a reviewed boot-memory map. They must satisfy the current builder/runtime alignment and size checks, fit reported RAM, avoid firmware reservations, and preserve Android's live FDT and ramdisk. The source checker is the final definition of supported bounds.

Use the stock ARM64 kernel’s `text_offset` and its normal physical entry to determine `android_load`.

## Prepare the ESP

Identify the existing internal FAT ESP by its GPT type and record its PARTUUID. For this initial port exactly one internal ESP may be present. Keep a backup of its EFI directory and any existing `ubootefi.var` before testing a new configuration. From the installed Linux system, identify the mount with `lsblk -o NAME,PARTTYPE,PARTUUID,FSTYPE,MOUNTPOINTS`.

For an ARM64 GRUB fallback installation, mount the intended ESP at `/boot/efi` and the installation’s real boot directory at `/boot`. Once those paths are verified, the following command places GRUB at the standard fallback path. It can replace an existing fallback loader. GRUB also needs a configuration pointing to the installed Linux kernel, initramfs and root filesystem.

```sh
sudo grub-install --target=arm64-efi --efi-directory=/boot/efi --boot-directory=/boot --removable --no-nvram
ls -l /boot/efi/EFI/BOOT/BOOTAA64.EFI
```

For a distribution-path installation, keep its loader (for example, `/EFI/debian/grubaa64.efi`) and a boot entry referring to it. Linux runtime edits should be saved before restarting. [EFI variables](ESP-VARIABLES.md) · [GNU GRUB manual, installation](https://www.gnu.org/software/grub/manual/grub/grub.pdf)

## 4. Build and inspect a candidate

After the inputs and physical layout are reviewed, the host-side command shape is:

```sh
python3 tools/build_menu.py \
  --android private/android-boot.img \
  --android-dtb private/android-handoff.dtb \
  --board-dtb private/linux/linux.dtb \
  --layout private/layout.json \
  --boot-capacity ACTUAL_PARTITION_BYTES \
  --output .build/pipa-candidate
.venv/bin/python tools/verify_arm64.py --directory .build/pipa-candidate
```

Replace `ACTUAL_PARTITION_BYTES` with the independently measured boot partition size. An existing output directory is rejected so previous reports and candidates are not silently overwritten.

Review `report.json`, `qa.json` and the image hash together. A passing report remains `hardware_tested: false` and `installation_supported: false`. It is not permission to flash.

## 5. Qualify a temporary boot first

Arrange an observed RAM-only test with a tester who has recovery access. First confirm that ABL reached U-Boot’s reset and handed it a valid Android FDT in `x0`. Compare the live board ID, slot information and Android ramdisk range with the baseline. Check the menu and its three buttons. Boot Android. On a separate run choose Linux, verify a fallback boot into GRUB and Linux, then test a registered boot entry across a cold boot. Check display, touch, root filesystem, available RAM and EFI variables from Linux. The menu is temporary in RAM, but EFI variables and the OS can write to the ESP. Preserve logs and exact image hashes. A black screen alone does not identify which boot stage failed.

Do not use a temporary menu to change slots, alter verification policy or repair GPT metadata. Those are separate operations absent from this port.

Only after reproducible hardware results can a permanent installer and complete recovery guide be designed for the proven layout. No permanent installation is supported by this repository today.
