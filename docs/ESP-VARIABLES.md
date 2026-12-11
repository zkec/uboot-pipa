# EFI variables on the pipa ESP

This variant gives EFI loaders ordinary nonvolatile variables such as `BootOrder` and `Boot####`. U-Boot stores these in **`/ubootefi.var` on the selected internal EFI System Partition**. They belong to this U-Boot installation. Xiaomi’s ABL and Android retain their own boot settings. [Pinned file backend](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/lib/efi_loader/efi_var_file.c)

| When a variable changes | What happens |
| --- | --- |
| An EFI application sets an ordinary nonvolatile variable before `ExitBootServices()` | U-Boot writes the variable store to the ESP. A later U-Boot start loads it. |
| EFI-booted Linux changes an ordinary nonvolatile variable through `efivarfs` | The runtime service updates RAM. Write U-Boot’s snapshot back to the ESP to preserve that change across a power cycle. |
| The tablet boots through the Android choice | That choice passes Android its stock kernel handoff. It does not supply U-Boot EFI runtime services to Android. |

`efivarfs` presents UEFI variables as files under Linux. The directory contains one file per variable. Its contents come from firmware runtime calls. U-Boot’s single on-disk file holds the serialized persistent values. Each Linux efivarfs file starts with four bytes of attributes which the on-disk data format omits. [Linux efivarfs](https://docs.kernel.org/filesystems/efivarfs.html) · [U-Boot runtime implementation](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/lib/efi_loader/efi_variable.c)

## Save changes from Linux

Use an AArch64 EFI loader or Linux EFI stub and a Linux kernel with `CONFIG_EFI` and `CONFIG_EFIVAR_FS`. Confirm that the firmware exposes its variable service and identify the **unique internal ESP** from its GPT type and partition UUID.

```sh
findmnt --mountpoint /sys/firmware/efi/efivars
ls /sys/firmware/efi/efivars/VarToFile-b2ac5fc9-92b7-4acd-aeac-11e818c3130c
lsblk -o NAME,TRAN,PARTTYPE,PARTUUID,FSTYPE,MOUNTPOINTS
```

The ESP has GPT type `c12a7328-f81f-11d2-ba4b-00a0c93ec93b` and a FAT filesystem. Its **PARTUUID** identifies that particular partition. Mount the ESP read-write at a known mount point. After changing a boot entry, run the following from this repository, substituting that mount point and the actual PARTUUID. The helper requires Python 3 and util-linux.

```sh
sudo python3 tools/sync_esp_variables.py --esp /boot/efi --partuuid YOUR-ESP-PARTUUID
```

The helper verifies the mount and PARTUUID, reads the path and variable snapshot published by U-Boot, checks the format, length and CRC, and saves it with a same-directory rename and flush. Run it after your last variable change and before reboot. Repeating it with an identical snapshot skips the write. Some distributions already sync writes made through their patched `libefivar`; check your package and tools before depending on automatic persistence. [Debian efivar patch](https://sources.debian.org/patches/efivar/39-2/) · [Variable-store protocol](https://arm-software.github.io/ebbr/)

Someone with write access to the ESP can replace or delete the file. The runtime path rejects authenticated variable writes. Secure Boot key storage and Qualcomm protected NVRAM require a different trust and storage implementation. [Pinned storage options](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/lib/efi_loader/Kconfig)

## Reproduce the host checks

Use an x86-64 Linux build host, the dependencies for [upstream U-Boot sandbox](https://docs.u-boot.org/en/latest/arch/sandbox/sandbox.html), plus `sfdisk`, `mkfs.fat` and `fdtput`. The following creates a clean local checkout of the upstream commit, without the Qualcomm board's ARM64-specific patches. Run from the root of this repository.

```sh
git clone --depth 1 --branch v2026.10 https://github.com/u-boot/u-boot.git .build/esp-sandbox-source
test "$(git -C .build/esp-sandbox-source rev-parse HEAD)" = 5508406582f6f7120dce0c4b3059819a41788db2
make -C .build/esp-sandbox-source O="$PWD/.build/esp-sandbox" sandbox_defconfig
make -C .build/esp-sandbox-source O="$PWD/.build/esp-sandbox" -j4 u-boot u-boot.dtb
cp .build/esp-sandbox/u-boot.dtb .build/esp-sandbox/offline.dtb
fdtput -t s .build/esp-sandbox/offline.dtb /ethrawbus status disabled
python3 tools/test_esp_variables.py --sandbox .build/esp-sandbox/u-boot --dtb .build/esp-sandbox/offline.dtb
```

The host test creates a GPT/FAT32 disk in a temporary directory. Separate U-Boot processes create and restore a boot option, its boot order and an ordinary variable. A second test passes a real U-Boot variable snapshot through the Linux helper using the efivarfs byte format, then boots a fresh U-Boot process from the resulting disk. Upstream’s “variables at runtime” EFI self-test also passed after `ExitBootServices()` in host sandbox. In a separate AArch64 QEMU test, Linux mounted real efivarfs and a disposable FAT ESP, changed an ordinary variable, and saved the U-Boot export before powering off. A second Linux boot recovered the same value. The guest used a C test program for the export. [Validation details](VALIDATION.md) Physical pipa storage, Linux firmware mappings and power-cycle behavior still need testing on the tablet.
