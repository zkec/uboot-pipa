# Validation recorded on 2026-12-11

All results below are host-side. No pipa tablet was available, no tablet was accessed, and no firmware was flashed or published.

- Pinned upstream U-Boot built successfully for the pipa menu configuration with an ARM64 cross compiler.
- **50 unit tests passed**, covering Android boot-image v0–v4 parsing/repacking, native extraction, RAM-plan rejection, read-only inspection/inventory, PM8150 reboot-policy checks, renderer bounds and optimized-Python refusal.
- **21 ARM64 wrapper cases passed** in Unicorn using a synthetic combined boot image. Cases check accepted EL1/EL2 handoffs, identity/memory changes, malformed DTs, buffer collisions and fallback preservation of Android kernel/DT/initrd data. Execution stops at the U-Boot or Android entry address. It does not run either OS or validate physical EL2 availability.
- Control-tree generation was checked with the actual pinned upstream `sm8250-xiaomi-pipa.dtb`, including its zero-size memory placeholder and portrait framebuffer.
- The portrait preview was inspected. The actual renderer’s memory bounds, padded rows and RGB/BGR output were tested at portrait and landscape sizes.
- Source packaging excludes private inputs, compiled binaries, synthetic images and keys.

Build reports intentionally retain `hardware_tested: false` and `installation_supported: false`. These results do not establish Android acceptance, working physical buttons/display, Linux boot, secure services, suspend or recovery on pipa. See [bring-up](BRINGUP.md) for the remaining work.

Reproduce the checks using [DEVELOPMENT.md](DEVELOPMENT.md). CI is configured, but no hosted GitHub Actions result is claimed here.
