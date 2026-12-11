# How the ESP remembers a boot choice

An EFI boot entry records where to find a loader such as GRUB. U-Boot saves ordinary settings in a file named `ubootefi.var` at the top of the internal EFI System Partition (ESP). The GRUB program itself lives in a separate `.efi` file on that partition.

| Setting | Meaning |
| --- | --- |
| `Boot0007` | An example numbered entry with the name and location of a loader. Other entries use other numbers. |
| `BootOrder` | The order in which U-Boot tries saved entries. |
| `BootNext` | An optional entry to try just once, before the others. |
| `/EFI/BOOT/BOOTAA64.EFI` | The file U-Boot tries if it cannot load a saved entry. An ARM64 GRUB installation can put a loader here. |

**Choosing Linux can write to the ESP before the operating system starts.** On a fresh virtual ESP, U-Boot created `ubootefi.var` to save its default language. It did this even when the EFI loader was missing. Consuming a one-time boot entry can update the file again. Anyone with write access to the ESP can replace these settings. Qualcomm protected storage and authenticated Secure Boot variables are outside this implementation. [U-Boot file backend](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/lib/efi_loader/efi_var_file.c)

## Save a change you made in Linux

When a running Linux system changes an EFI variable, this firmware keeps that change in memory. The supplied helper saves the new settings to the ESP so they survive a power cycle. Use it after deliberately changing a boot entry. A successful save is a write to storage.

1. In the **EFI-booted Linux system**, open a terminal in this repository. Check that Linux can see the firmware variables and the ESP.

   ```sh
   findmnt --mountpoint /sys/firmware/efi/efivars
   ls /sys/firmware/efi/efivars/VarToFile-b2ac5fc9-92b7-4acd-aeac-11e818c3130c
   lsblk -o NAME,PARTTYPE,PARTUUID,FSTYPE,MOUNTPOINTS
   ```

2. Find the **internal** FAT partition with GPT type `c12a7328-f81f-11d2-ba4b-00a0c93ec93b`. The separate `PARTUUID` column gives that partition’s own ID. Confirm its read-write mount point. If the first command showed no mount, or the second file was missing, stop here. The helper needs a kernel with EFI runtime support and `efivarfs`.

3. Substitute the mount point and partition ID you just checked. For example, when the ESP is mounted at `/boot/efi`, replace `YOUR-ESP-PARTUUID` in this command.

   ```sh
   sudo python3 tools/sync_esp_variables.py --esp /boot/efi --partuuid YOUR-ESP-PARTUUID
   ```

   Success prints `Saved U-Boot EFI variables to the ESP.` An identical snapshot prints `ESP already up to date.` The helper checks the partition, file format and checksum before replacing the file. Some Linux distributions already save changes through their EFI tools. [Sync helper](../tools/sync_esp_variables.py) · [Linux EFI variable files](https://docs.kernel.org/filesystems/efivarfs.html)

## Optional PC test for variable storage

The [QEMU GRUB test](DEVELOPMENT.md#run-real-arm64-grub-in-qemu) exercises a saved entry across two emulated boots. For a closer check of the file format, the project also has a test for **U-Boot sandbox**, a version of U-Boot that runs as a normal Linux program. It makes and discards its own disk image. A physical tablet is unnecessary.

On an x86-64 Debian or Ubuntu build computer, first complete the build in the README. The sandbox uses the U-Boot source revision downloaded by that build. Install the additional disk utilities and start a fresh source checkout.

```sh
sudo apt install fdisk dosfstools
git clone --no-checkout .build/u-boot-esp-source .build/esp-sandbox-source
git -C .build/esp-sandbox-source checkout --detach 5508406582f6f7120dce0c4b3059819a41788db2
```

Configure a terminal-only sandbox. The options below skip unrelated test commands, firmware packaging tools and the graphical display. The final make command skips the optional Python device-tree binding.

```sh
src=.build/esp-sandbox-source
out="$PWD/.build/esp-sandbox"
make -C "$src" O="$out" sandbox_defconfig
"$src/scripts/config" --file "$out/.config" -d UNIT_TEST -d CMD_UPL \
  -d FIT_CIPHER -d TOOLS_KWBIMAGE -d TOOLS_MKEFICAPSULE \
  -d EFI_CAPSULE_AUTHENTICATE -d SANDBOX_SDL
make -C "$src" O="$out" olddefconfig
make -C "$src" O="$out" CONFIG_PYLIBFDT= -j4 u-boot u-boot.dtb
cp "$out/u-boot.dtb" "$out/offline.dtb"
fdtput -t s "$out/offline.dtb" /ethrawbus status disabled
python3 tools/test_esp_variables.py --sandbox "$out/u-boot" --dtb "$out/offline.dtb"
```

Look for the final `PASS` line. This checks a saved boot entry, an entry that should disappear on restart, the sync helper’s data format, and EFI variable access after the firmware hands control to the OS. A separate ARM64 VM test booted Linux twice and recovered a saved variable. Skipping the save lost the change. Storage access and persistence on a physical Pad 6 still require a device test. [Sandbox test code](../tools/test_esp_variables.py)
