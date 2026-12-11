# Keep the menu installed, or go back to the original boot

**For the first physical Pad 6 test, use the [one-boot guide](TABLET.md).** A temporary test ends on restart. Installing makes the bootloader load the new menu on later restarts by replacing one slot’s `boot` partition. The project has verified the build on computers. It has **no hardware-verified permanent installer or recovery result for pipa** yet.

## 1. Save the original boot partition

Do this **before** trying the menu. Keep the backup on the computer and copy it somewhere safe. It is what lets you undo a permanent install. A signed, full-partition backup is valuable for restoring the tablet even if the menu builder rejects it as input.

The example reads the active boot partition from **already-rooted Android**, with USB debugging authorized. Start Android normally on the intended slot. Run the whole block in a Linux terminal on the **PC**, from the project folder, with only that tablet connected. It creates a new `private/recovery` folder. If that folder already exists, keep your existing backup and use a fresh checkout for a new capture.

```sh
(
  set -eu
  umask 077
  test "$(adb shell getprop ro.product.device | tr -d '\r')" = pipa
  suffix=$(adb shell getprop ro.boot.slot_suffix | tr -d '\r')
  case "$suffix" in _a|_b) ;; *) echo 'Unknown active slot'; exit 1 ;; esac
  part="boot$suffix"
  dev="/dev/block/by-name/$part"
  mkdir -p private
  mkdir private/recovery
  cd private/recovery
  adb shell getprop ro.build.fingerprint > android-build.txt
  bytes=$(adb shell "su -c 'blockdev --getsize64 $dev'" | tr -d '\r')
  case "$bytes" in ''|*[!0-9]*|0) echo 'Could not measure boot partition'; exit 1 ;; esac
  adb exec-out "su -c 'cat $dev'" > "$part.img"
  test "$(stat -c %s "$part.img")" = "$bytes"
  adb shell "su -c 'sha256sum $dev'" | tr -d '\r' | awk 'NF == 2 {print $1}' > device-hash.txt
  printf '%s  %s.img\n' "$(cat device-hash.txt)" "$part" > SHA256SUMS
  sha256sum --check SHA256SUMS
  printf '%s\n' "$bytes" > boot-capacity.txt
  printf '%s\n' "$part" > boot-partition.txt
)
```

Expect **`boot_a.img: OK`** or **`boot_b.img: OK`**. `boot-partition.txt` records which partition was read. If this fails, stop and keep the error. Without Android root, an existing trusted recovery or native Linux with access to the same named block device can supply the full backup. Match its size and SHA-256 to a separate read of that partition. Keep the original matching Xiaomi firmware and know how to return to bootloader fastboot with hardware buttons. Root access is only needed for this Android backup method.

## 2. Decide whether to go beyond a temporary test

First complete the [tablet guide](TABLET.md). Verify the **same** candidate starts the menu and both Android and Linux using `fastboot boot`. Confirm the tablet still starts its original system after a normal restart, and that you can return to fastboot over USB.

Xiaomi’s bootloader can apply different verification rules to an image read from storage. Repacking changes the signed data. A successful RAM boot alone cannot establish that the installed image will boot. If your firmware requires a signature this build cannot supply, or the backup or fastboot recovery route is missing, **stop at the temporary test**. Keep the backup matched to the installed Android build and slot. After an Android update, repeat the backup and build steps for that firmware.

## 3. Manual install for a hardware tester

**This step writes to the tablet.** Use it only if you accept that the next boot can fail and you are ready to restore the backup. The commands assume the backup from step 1 and the tested candidate at `.build/pipa-candidate/selector.img`. If you used another backup method, save the full image, partition name, size and independently verified hash with the filenames shown in step 1 before continuing.

Enter **bootloader fastboot** on that same tablet. From the PC run:

```sh
fastboot devices
fastboot getvar product
fastboot getvar current-slot
cat private/recovery/boot-partition.txt
(cd private/recovery && sha256sum -c SHA256SUMS)
(cd .build/pipa-candidate && sha256sum -c selector.img.sha256)
```

You should see one tablet, product `pipa`, and both checksums passing. If fastboot reports slot `a`, the recorded partition must be `boot_a`; for `b`, it must be `boot_b`. Stop if anything differs. Verify `report.json` says `"synthetic": false` and that `qa.json` refers to this image hash. Keep the same tablet connected in fastboot.

Run this block only when you intend to **replace the recorded boot partition**:

```sh
(
  set -eu
  part=$(cat private/recovery/boot-partition.txt)
  case "$part" in boot_a|boot_b) ;; *) echo 'Invalid backup partition'; exit 1 ;; esac
  fastboot getvar product 2>&1 | grep -Eq '(^|[[:space:]])product:[[:space:]]*pipa[[:space:]]*$'
  fastboot getvar current-slot 2>&1 | grep -Eq "(^|[[:space:]])current-slot:[[:space:]]*${part#boot_}[[:space:]]*$"
  (cd private/recovery && printf '%s  %s.img\n' "$(cat device-hash.txt)" "$part" | sha256sum -c -)
  cd .build/pipa-candidate
  sha256sum -c selector.img.sha256
  python3 - <<'CHECK'
import hashlib, json
from pathlib import Path
report = json.loads(Path("report.json").read_text())
qa = json.loads(Path("qa.json").read_text())
image = hashlib.sha256(Path("selector.img").read_bytes()).hexdigest()
if (report["synthetic"] is not False or report["device"] != "pipa" or
        report.get("direct_entry_qa_passed") is not True or
        image != report["image_sha256"] or image != qa["image_sha256"]):
    raise SystemExit("Stop: image or QA report does not match a tested device candidate")
CHECK
  fastboot flash "$part" selector.img
  fastboot reboot
)
```

Wait for the menu to appear **without another `fastboot boot`**. Start Android, restart, then start Linux. Keep the image hash and the result for that exact firmware. If fastboot rejects the write or the stored image fails to boot, use the backup. Leave the bootloader unlocked while using a custom image. [Android fastboot commands](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fastboot/README.md) · [Android bootloader lock states](https://source.android.com/docs/core/architecture/bootloader/locking_unlocking)

## 4. Restore the original boot image

Enter Xiaomi bootloader fastboot. If the tablet is stuck, hold Power until it restarts, then hold Volume Down as it starts. Reconnect USB. Check `fastboot devices` and `fastboot getvar product` again. Use the backup from **this tablet, this firmware and the partition you wrote**. The recorded target matters even if the bootloader changed the active slot after a failed boot.

```sh
(
  set -eu
  cd private/recovery
  part=$(cat boot-partition.txt)
  case "$part" in boot_a|boot_b) ;; *) echo 'Invalid backup partition'; exit 1 ;; esac
  printf '%s  %s.img\n' "$(cat device-hash.txt)" "$part" | sha256sum -c -
  fastboot getvar product 2>&1 | grep -Eq '(^|[[:space:]])product:[[:space:]]*pipa[[:space:]]*$'
  test "$(stat -c %s "$part.img")" = "$(cat boot-capacity.txt)"
  fastboot flash "$part" "$part.img"
  fastboot reboot
)
```

If the original system does not return, record the fastboot error or current slot and use the recovery procedure for that exact Xiaomi firmware. There is no need to erase user data or write `vendor_boot`, `dtbo`, `vbmeta` or the other slot as part of this guide. Restoring the boot partition restores its boot image; files written separately by Linux, Android or an EFI loader have their own backups.
