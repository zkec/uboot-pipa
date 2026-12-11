# Build an image for your tablet and try it once

Finish the PC build in the [README](../README.md) first. This guide uses a Xiaomi Pad 6 (`pipa`) with an already unlocked bootloader, working Android and an existing Linux installation. Keep verified original boot and recovery backups on your PC and check that you can reach Xiaomi fastboot. If you only have Android, you can collect the Android files and run the PC tests now.

Run the commands **on the PC, from the project folder**, except where marked **tablet**. Keep this terminal open through the test. Connect one tablet by USB.

## 1. Identify your Android installation

Start Android normally. Enable USB debugging, accept the prompt for this PC and run:

```sh
mkdir -p private
adb devices
adb shell getprop ro.product.device
adb shell getprop ro.build.fingerprint
adb shell getprop ro.boot.slot_suffix
```

Look for one connected tablet marked `device`, codename `pipa`, and slot `_a` or `_b`. Write down the build fingerprint and slot. The menu will use that same slot.

Copy the Android boot image that already works on **that slot** to `private/android-boot.img`. For an unmodified installation, use `images/boot.img` from the extracted Xiaomi fastboot ROM matching that exact Android build and region. For an installation with a custom kernel or root-patched boot image, use your verified backup of the working image. Save an independent recovery copy on your PC. [Back up a boot partition from rooted Android](INSTALL.md#1-save-the-original-boot-partition)

The input must be an Android boot image that the inspection in step 4 accepts. If the inspector reports an unsupported AVB footer or signature, keep the backup intact and obtain a compatible image from the same build.

## 2. Get Android’s device tree

A **DTB** is a file describing the hardware and its memory. **On every boot**, Xiaomi’s bootloader supplies the current Android DTB automatically. **While making the image on the PC**, this port also uses a saved copy to check the board, RAM and reserved addresses. Android later receives the live tree from that boot. A stock DTB inside a firmware archive predates Xiaomi’s boot-time changes. **Building U-Boot or running the PC tests requires no Android capture.**

With Android running, copy the raw tree and check its board ID before giving it its final name:

```sh
adb exec-out cat /sys/firmware/fdt > private/android-handoff.part &&
  test "$(fdtget -t x private/android-handoff.part / qcom,board-id)" = "34 0" &&
  mv private/android-handoff.part private/android-handoff.dtb
```

If reading is denied and **Android is already rooted**, use its existing root access:

```sh
adb exec-out 'su -c "cat /sys/firmware/fdt"' > private/android-handoff.part &&
  test "$(fdtget -t x private/android-handoff.part / qcom,board-id)" = "34 0" &&
  mv private/android-handoff.part private/android-handoff.dtb
```

Continue only after a successful capture. A missing file, an empty result or a different ID needs investigation with someone familiar with that firmware. A Linux boot supplies a different tree. Keep device captures private. [What Android’s kernel exports](https://www.kernel.org/doc/Documentation/ABI/testing/sysfs-firmware-ofw)

## 3. Get the Linux boot files

If you already have a working native pipa Linux boot image in the supported v0 format, copy it to `private/native-linux-boot.img`. Run this once with a **new** output directory:

```sh
python3 tools/extract_linux.py --boot private/native-linux-boot.img --output private/linux
```

Otherwise, create `private/linux/` and copy these four files from the build that already boots Linux on this tablet:

| Filename to use | What to copy |
| --- | --- |
| `Image.gz` | ARM64 Linux kernel (raw Image or gzip). |
| `initramfs.gz` | Its matching startup archive containing `/init` (newc or gzip-compressed newc). |
| `linux.dtb` | The Linux board DTB for `xiaomi,pipa`. |
| `cmdline.txt` | One line of kernel arguments from the **working Linux** boot configuration, including how it finds the root filesystem. |

Keep the matching kernel modules and device firmware on the installed Linux filesystem. This branch bundles those four boot inputs into the menu image.

## 4. Check the files and the RAM plan

Back **on the PC**, inspect the three inputs together:

```sh
python3 tools/inspect_inputs.py \
  --android private/android-boot.img \
  --android-dtb private/android-handoff.dtb \
  --linux-dtb private/linux/linux.dtb \
  --output private/input-report.json
```

Look for `"format_checks_passed": true`. The report lists RAM banks, reserved memory, Android’s ramdisk range when available, and boot image header fields. Use a fresh output filename on a repeat run.

The last file, `private/layout.json`, tells U-Boot where it can put things in RAM. **The project has no verified RAM plan for a physical pipa yet.** For the first tablet, give the report and firmware build privately to the person reviewing the port. They need the Android kernel’s actual load address from this firmware’s bootloader or an early boot measurement. A legacy header may record it in the report at `inputs.android.sections.kernel.address`. Newer headers can omit it.

Use this template for the file. Each `null` needs a reviewed address or size in bytes, written as a number or a quoted hexadecimal value. The builder will reject an unfinished template.

```json
{
  "device": "pipa",
  "schema": 1,
  "android_load": null,
  "control_dtb": null,
  "linux_dtb": null,
  "linux_load": null,
  "linux_initrd": null,
  "uboot_arena_start": null,
  "uboot_arena_size": null
}
```

`android_load` is the physical load address. `control_dtb` and `linux_dtb` each need 2 MiB of free space. `uboot_arena_start` and `uboot_arena_size` describe U-Boot’s working memory, aligned to 2 MiB and sized between 128 and 512 MiB. `linux_load` and `linux_initrd` hold the expanded Linux kernel and its startup archive. The kernel’s own alignment rules also apply. The regions must be separate from each other, the Android tree, its ramdisk and reserved memory. If the addresses are unknown, stop at this step. Values from the PC emulator can overwrite live data on the tablet.

## 5. Measure the boot partition and build the image

Save your work on the tablet. With Android running, start **bootloader fastboot**. The following commands read the device and slot:

```sh
adb reboot bootloader
fastboot devices
fastboot getvar product
fastboot getvar current-slot
```

Check for a single device, `pipa`, and the same slot recorded in step 1. For slot **a** run `fastboot getvar partition-size:boot_a`. For slot **b** use `fastboot getvar partition-size:boot_b`. Copy only the size it prints, including `0x` if present. If the bootloader cannot report it, obtain the byte size of that named partition from the tablet’s working Linux with `lsblk -b -o NAME,PARTLABEL,SIZE`. The verified backup recipe also saves the size in `private/recovery/boot-capacity.txt`. The ROM file itself can be smaller than the partition.

On the **PC**, enter the measured size when prompted. If you used the verified backup recipe, replace the prompt and `read` lines with `BOOT_CAPACITY=$(cat private/recovery/boot-capacity.txt)`. Start with a fresh output directory. If a previous attempt used `.build/pipa-candidate`, choose another name for `candidate` and keep using that name for the rest of the guide.

```sh
printf 'Boot partition size (bytes or 0x hex): '
read -r BOOT_CAPACITY
candidate=.build/pipa-candidate
python3 tools/build_menu.py \
  --android private/android-boot.img \
  --android-dtb private/android-handoff.dtb \
  --linux private/linux \
  --layout private/layout.json \
  --boot-capacity "$BOOT_CAPACITY" \
  --output "$candidate"
```

After it succeeds, check the image and print the hash of the Android input for comparison:

```sh
.venv/bin/python tools/verify_arm64.py --directory "$candidate" &&
  (cd "$candidate" && sha256sum -c selector.img.sha256) &&
  sha256sum private/android-boot.img
```

Expect the ARM64 tests to pass and `selector.img: OK`. Check `report.json` in that directory for `"synthetic": false`, the expected boot image hash under `original_android_boot_sha256`, and your partition capacity. `qa.json` records the tested image hash. A host pass completes the PC checks. Only a physical trial can show whether this firmware boots it.

## 6. Try the menu for one boot

Return the tablet to **bootloader fastboot** if needed. Keep the same active slot, confirm the connected device and send the **checked** image from the PC:

```sh
fastboot devices
fastboot getvar current-slot
fastboot boot "$candidate/selector.img"
```

Use Volume Up or Down to highlight **Android** and press Power once. Check that the ordinary Android lock screen appears. A normal restart returns to the installed boot image. For the Linux trial, use `adb reboot bootloader` from working Android and send the same `fastboot boot` command again. Choose **Linux** this time. Expect the installed Linux login. Run `uname -r` and compare the result with `kernel_release` in the PC’s `report.json`. Check your root filesystem with `findmnt /`.

`fastboot boot` downloads the menu into RAM. The operating system can still write to its files. If fastboot rejects the image, keep its exact error and use `fastboot reboot`. If the screen goes black and fastboot has disconnected, hold Power to restart, release it at the logo and check the original boot. If necessary, hold Volume Down as it restarts to return to Xiaomi fastboot. Record which screen appeared, along with the slot, image hash and firmware build, before changing anything else. [Fastboot command reference](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fastboot/README.md)

For permanent installation and recovery status, read [Install and recover](INSTALL.md).
