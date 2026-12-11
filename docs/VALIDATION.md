# ESP version validation

The tests use synthetic Android inputs, a pinned pipa device tree and disposable disk images. The following checks exercised the firmware and its storage formats.

| Target | What ran |
| --- | --- |
| Pipa firmware, cross-compiled for ARM64 | Android’s own mkbootimg and unpack_bootimg round-tripped header versions 0 through 4, raw and gzip kernels, the original Android ramdisk and applicable companion sections. The pipa command retained the live Android DT pointer at kernel entry. Unicorn executes the linked entry, relocation, Android handoff, EFI memory policy and boot command. The ESP test substitutes devices and firmware calls to exercise missing media, ambiguous partitions, the fallback and a registered entry. |
| ARM64 QEMU and real GRUB | With an empty variable store, the same ESP boot function launched a real ARM64 GRUB executable at `/EFI/BOOT/BOOTAA64.EFI`. A boot entry for a second GRUB at `/EFI/debian/grubaa64.efi` was then saved. A fresh VM process using the same disk launched that second file. Each executable printed a different marker. QEMU supplied a virtio disk and its own board DT. [ARM64 QEMU test](../tools/test_esp_qemu.py) |
| Real Linux efivarfs on AArch64 QEMU | GRUB started Linux 7.3.0 using the EFI stub. The first VM wrote and read an ordinary nonvolatile EFI variable, exported the U-Boot snapshot, flushed the FAT ESP and powered off. A second VM read the same value from its own mounted efivarfs. In a separate pair of boots, skipping the save made the new variable disappear. The disposable guest used a small C test program for the export; the repository’s Python helper was tested separately. |
| Upstream U-Boot sandbox | The FAT variable store retained a boot entry and its order across process restarts. A volatile variable disappeared. The EFI runtime self-test ran after `ExitBootServices()`. The sync helper restored an exported snapshot and rejected bad data. [Variable test](../tools/test_esp_variables.py) |

The source-level board checks cover the UFS clock, PHY, reset and DMA wiring in the pinned pipa DT. Eight additional checks execute the cross-compiled SM8250 clock code with emulated registers.

On both the synthetic tree and the upstream pipa tree, the ARM64 emulator ran the firmware instructions that enable the MMU and caches. The test walked the primary and emergency page tables at the boundaries of every mapped range, including the framebuffer and Qualcomm shared memory. It also checked that the Android handoff disables address translation and the data cache. These checks exercise the emitted ARM64 code. Measuring UFS DMA coherency still requires hardware.

## Reproduction

Run `make test`, `make build` and `make synthetic-check` from this branch. The synthetic image contains a fake Android kernel and must only be used by the host tests. The generated `qa.json` identifies the image tested. [Build instructions](DEVELOPMENT.md)

## Hardware still needed

Only a physical pipa can verify the Xiaomi ABL handoff, internal UFS link and DMA, board display and keys, Android startup, and Linux startup and variable persistence on the tablet. Check those with a temporary boot and verified backups before considering installation. [First-device checklist](BRINGUP.md)
