# Real-device bring-up

This is a development checklist, **not an installation guide**. The repository currently has no qualified pipa image, flashing script or slot-switch procedure.

## 1. Establish the working baseline

Record the tablet's codename, firmware build, RAM size, currently selected slot, native Linux kernel release and root-filesystem identity. Verify that Android and native Linux already boot independently. Save original boot images and relevant companion metadata in private backups outside the tablet.

Linux must have matching modules and firmware for the kernel supplied to the builder. Preserve a known-working recovery route throughout the experiment.

## 2. Collect the exact inputs

The builder requires an unwrapped Android boot image from that device, its actual ABL handoff DTB, and the working native Linux components. A DTB from Linux describes Linux hardware support; it is not the same as Android's bootloader-patched DTB. Captures may contain identifiers and should stay under the ignored `private/` directory.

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

`tools/layout.py` accepts a schema-1 JSON object with these fields. Addresses may be integers or hexadecimal strings.

| Field | Meaning |
| --- | --- |
| `schema` | `1` |
| `device` | `"pipa"` |
| `android_load` | Actual destination where ABL loads the direct-entry ARM64 image |
| `control_dtb` | Separate destination for U-Boot's control DTB |
| `linux_dtb` | Separate destination for the Linux handoff DTB |
| `linux_load` | Native Linux kernel destination |
| `linux_initrd` | Native Linux initramfs destination |
| `uboot_arena_start` | Beginning of an isolated U-Boot relocation/heap/stack arena |
| `uboot_arena_size` | Size of that arena |

There is deliberately no real-device example address set. Determine addresses from the same tablet's handoff and a reviewed boot-memory map. They must satisfy the current builder/runtime alignment and size checks, fit reported RAM, avoid firmware reservations, and preserve Android's live FDT and ramdisk. The source checker is the final definition of supported bounds.

Use the stock ARM64 kernel’s `text_offset` and its normal physical entry to determine `android_load`. For Linux, verify the actual destination selected by U-Boot’s `booti_setup()`. A kernel that requires the base of RAM has fewer valid placements than a relocatable kernel. The builder checks this before packaging. Synthetic and sheng plans describe different memory maps.

## 4. Build and inspect a candidate

After the inputs and physical layout are reviewed, the host-side command shape is:

```sh
python3 tools/build_menu.py \
  --android private/android-boot.img \
  --android-dtb private/android-handoff.dtb \
  --linux private/linux \
  --layout private/layout.json \
  --boot-capacity ACTUAL_PARTITION_BYTES \
  --output .build/pipa-candidate
.venv/bin/python tools/verify_arm64.py --directory .build/pipa-candidate
```

Replace `ACTUAL_PARTITION_BYTES` with the independently measured boot partition size. An existing output directory is rejected so previous reports and candidates are not silently overwritten.

Review `report.json`, `qa.json` and the image hash together. A passing report remains `hardware_tested: false` and `installation_supported: false`. It is not permission to flash.

## 5. Qualify a temporary boot first

Arrange an observed RAM-only test with a tester who has recovery access. First confirm that ABL reached U-Boot’s reset and handed it a valid Android FDT in `x0`. Compare the live board ID, slot information and Android ramdisk range with the baseline. Check the menu, display and all three buttons. Test Android and native Linux separately using the same candidate, then check their ordinary device functions and clean restart/shutdown behavior. Preserve logs and exact image hashes. A black screen alone does not identify which boot stage failed.

Do not use a temporary menu to change slots, alter verification policy or repair GPT metadata. Those are separate operations absent from this port.

Only after reproducible hardware results can a permanent installer and complete recovery guide be designed for the proven layout. No permanent installation is supported by this repository today.
