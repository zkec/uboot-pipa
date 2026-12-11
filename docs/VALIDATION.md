# Host validation for direct ABL entry

The pipa build was cross-compiled and checked on 2026-12-11. The OS images and ABL handoff used in these tests are synthetic. Hardware qualification requires a physical Xiaomi Pad 6.

| Check | What it establishes |
| --- | --- |
| Pinned AArch64 U-Boot build | The Qualcomm direct-entry firmware links from both a clean checkout and a checkout previously used for the old menu. |
| Android boot container | Android’s own `mkbootimg` and `unpack_bootimg` were used with v0 through v4 synthetic inputs. The packaged images retained the stock kernel payload, outer Android ramdisk, header command line and applicable DT sections. Cases covered raw and gzip storage and ARM64 text offsets of zero and 512 KiB. |
| Linux device tree | The builder also packaged the actual upstream `sm8250-xiaomi-pipa.dtb` alongside synthetic kernels and a synthetic ABL handoff. This exercises its DRAM placeholder, reserved regions and portrait framebuffer. |
| Host unit tests | All 54 tests passed. The suite checks supported image formats, input inspection, RAM plans, ARM64 Linux placement, PM8150 power policy, renderer bounds and verifier behavior. |
| ARM64 emulation | All 31 cases passed. The verifier starts at the packaged U-Boot reset instruction. It exercises incoming register capture, handoff validation and relocation. The Android command reaches the restored kernel entry with the original DT pointer in `x0` and zeros in `x1`–`x3`. A case with a different live slot checks against accidentally using the build-time capture. The Linux case runs U-Boot’s FIT accessors, gzip decompression and ARM64 placement code, then checks the decoded image hash, entry address and size. Cases also cover invalid maps, overlapping buffers and damaged payloads. |

The emulator supplies the firmware PSCI version and CPU state for alternate entry modes, and substitutes the final platform cleanup calls. Physical tests still need to establish how Xiaomi’s ABL loads an image on specific firmware, how its display and buttons behave, and whether either OS reaches userspace on pipa. See [BRINGUP.md](BRINGUP.md).

Run `make test`, `make build` and `make synthetic-check` as described in [DEVELOPMENT.md](DEVELOPMENT.md). For each candidate, `qa.json` records the exercised cases and the exact image digest. The source package is suitable for publishing. The synthetic test images contain fake kernels.
