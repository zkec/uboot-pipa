# Status and limits

**No physical pipa tablet has been tested with this port.** Host tests and a successful U-Boot build establish software properties only. They do not establish that a particular Xiaomi firmware will load the combined image or that the display, buttons and OS handoffs work on hardware.

| Component | Current scope |
| --- | --- |
| Menu artwork and geometry | Host-rendered portrait/landscape preview; framebuffer bounds tested |
| Android image handling | Bounded parsing/repacking of supported formats; synthetic fixtures |
| Direct U-Boot entry and RAM layout | Cross-built ARM64 code and synthetic handoff tests |
| Android / Linux boot | Implemented experimental handoffs; not tested on pipa |
| Restart / Bootloader / Power off | Source-verified PM8150/PSCI paths; not tested on pipa |
| Permanent installation | Not supplied |
| A/B slot switching | Not supplied |
| Automatic kernel/OTA updates | Not supplied |
| Linux installation or partitioning | Not supplied |
| EFI boot services and file-backed variables | Implemented for the internal ESP. Physical hardware and persistence remain unverified |
| Secure or hardware-backed EFI variables | Unverified on pipa. The ESP file store is writable by software with ESP access |

The reference Android handoff DTB and RAM plan must match the actual tablet and installed firmware. The build and runtime checks require a compatible memory map. Do not disable a guard just to get a build or boot to proceed.

Synthetic artifacts contain fake operating-system payloads. **Never boot or flash them.** Their addresses and partition capacity exist only for emulator tests and are not pipa recommendations.

Android firmware, bootloader behavior, panel initialization and memory reservations can vary. No compatibility claim is made for all pipa RAM/storage or firmware variants. The supplied build targets `pipa`; sharing a SoC family does not qualify another tablet.

An Android OTA can replace the boot image or change the stock Android payload and reference data. Linux kernel updates belong to the installed EFI loader and its kernel/module setup. There is no updater hook to repair a menu automatically. A future installer must define update and rollback procedures after both boot paths have been qualified on hardware.
