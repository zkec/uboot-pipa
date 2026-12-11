# Development

## Reproduce the host build

Install the [requirements](REQUIREMENTS.md), then run from the repository root:

```sh
make test
python3 tools/build_uboot.py --jobs 4
make synthetic-check
```

`build_uboot.py` checks out upstream U-Boot `v2026.10` at commit `5508406582f6f7120dce0c4b3059819a41788db2`, applies the pipa patches and configuration, copies the menu sources, and builds in `.build/`. It records the source/configuration hashes in `.build/u-boot-esp/build-manifest.json`.

An existing local U-Boot Git repository containing that commit can be used without changing its working tree:

```sh
python3 tools/build_uboot.py --source /path/to/u-boot --jobs 4
```

The source option shares local Git objects into the isolated `.build/` checkout. Keep the original object store available while using that build directory.

`make test` runs standard-library Python and native C tests. `make synthetic-check` generates a synthetic Android image and a board description, builds an ESP menu image and exercises compiled ARM64 entry, ESP selection and Android handoff routines in Unicorn. Both are host tests. **Never send synthetic images to a tablet.** These checks do not emulate Qualcomm secure firmware, ABL, the display controller or a complete Android/Linux boot.

For a new candidate, always use a fresh output directory. Repeat the synthetic check with `make synthetic-check FIXTURE_DIR=.build/synthetic-2 SYNTHETIC_OUT=.build/synthetic-menu-2` to preserve previous output. The build tools never flash an image or reboot a device.

## Run real ARM64 GRUB in QEMU

Once the cross-build is available, run the following to boot two distinguishable GRUB applications. It uses the same ESP boot function and a fresh virtual disk. QEMU supplies the board DT and a virtio controller to access that disk.

```sh
python3 tools/test_esp_qemu.py --jobs 4
```

The test needs `qemu-system-aarch64`, `sfdisk`, `mkfs.fat`, Mtools and `grub-mkimage` with matching ARM64 EFI modules. If the modules are elsewhere, pass `--grub-modules /path/to/arm64-efi`. The separate [NVRAM test instructions](ESP-VARIABLES.md) exercise U-Boot’s variable store across cold starts.

## Renderer and artwork

The same [`menu-render.h`](../assets/menu-render.h) is compiled into U-Boot and the host preview. Its content box scales and centers on pipa's portrait screen. The preview accepts optional dimensions, selected entry, BGR pixel order and failure-message state:

```sh
make preview
.build/preview/menu-preview 720 1152 0 > .build/preview/android.ppm
.build/preview/menu-preview 2880 1800 1 > .build/preview/linux-landscape.ppm
```

Selections are `0` Android, `1` Linux, `2` Restart, `3` Bootloader and `4` Power off. The checked-in PNG is a host rendering, not a photograph or proof of hardware operation.

The framebuffer tests cover all five choices, portrait and landscape geometries, row padding, RGB/BGR packing and invalid dimensions. Optional sanitizer instrumentation:

```sh
PIPA_RENDER_ASAN=1 python3 -m unittest discover -s tests -p test_renderer.py -v
```

The existing Android/Tux artwork can be reused without regeneration. See [artwork attribution](../assets/ARTWORK.txt) before changing or redistributing it.

## Source release

```sh
make public-check
make source-release
```

The release tool produces `dist/uboot-pipa-esp-source.zip` with a SHA-256 manifest. It includes source, documentation and artwork. It excludes `.git`, private input data, virtual environments, build output and the release directory itself. The checker rejects recognized firmware/executable payloads, key material, local home paths and private LAN addresses in the public file set.

Review `git diff` and the archive contents before publishing. Keep `private/` and `.build/` ignored. Do not publish device captures or an entire working development directory.

## Source references

- [Upstream U-Boot at the pinned revision](https://github.com/u-boot/u-boot/tree/5508406582f6f7120dce0c4b3059819a41788db2)
- [Pinned pipa device tree](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/dts/upstream/src/arm64/qcom/sm8250-xiaomi-pipa.dts)
- [Pinned PM8150 device tree](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/dts/upstream/src/arm64/qcom/pm8150.dtsi)
- [Qualcomm PON reboot driver in Linux](https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/power/reset/qcom-pon.c)
- [ARM64 Linux boot protocol](https://docs.kernel.org/arch/arm64/booting.html)
- [Android boot-image header documentation](https://source.android.com/docs/core/architecture/bootloader/boot-image-header)
- [Original sheng menu project](https://github.com/zkec/uboot-sheng)
