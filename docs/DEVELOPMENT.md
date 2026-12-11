# PC tests and source guide

Build the menu using the steps in the [README](../README.md). Run the commands below on the Linux computer, from the folder that contains the Makefile. You can leave the tablet disconnected for every test on this page.

## Check the build

| Command | What to look for |
| --- | --- |
| `make test` | The image-format, memory-layout and menu tests finish with `OK`. |
| `make build` | The compiler produces `.build/u-boot/u-boot-nodtb.bin`. This is the U-Boot part of a future boot image. |
| `make synthetic-check` | The test creates fake device files and runs the built ARM64 code in the Unicorn emulator. `.build/synthetic-menu/qa.json` lists the results. |
| `make preview` | Open `.build/preview/menu.ppm` to see the menu artwork. |

**Keep synthetic images on the computer.** They contain fake kernels. To repeat the check without overwriting the first result, give it two fresh folders.

```sh
make synthetic-check FIXTURE_DIR=.build/inputs-2 SYNTHETIC_OUT=.build/test-2
```

The ARM64 tests run the compiled U-Boot entry point, validate the memory plan, and follow the Android choice to the entry of a sample Android kernel with the live device tree. For Linux they check unpacking the bundled kernel and placing it in memory. Startup of the two real operating systems and operation of the screen and buttons still need testing on pipa. [Tablet guide](TABLET.md)

## Find the code

| If you want to understand… | Start here |
| --- | --- |
| Which upstream code the compiler uses | [Build script](../tools/build_uboot.py) and [upstream pipa board description](https://github.com/u-boot/u-boot/blob/5508406582f6f7120dce0c4b3059819a41788db2/dts/upstream/src/arm64/qcom/sm8250-xiaomi-pipa.dts) |
| How the PC puts the menu and the Android kernel into one image | [Image builder](../tools/build_menu.py) |
| How U-Boot receives the current Android device tree and checks it against the reference | [ARM64 entry](../src/pipa_menu/pipa_entry.S) and [handoff checks](../src/pipa_menu/pipa_direct.c) |
| What runs when you press Power on a choice | [Menu](../src/pipa_menu/pipa_menu.c), [Android handoff](../src/pipa_menu/pipa_android.c) and [native Linux boot commands](../configs/pipa.env) |

The build pins U-Boot `v2026.10` at `5508406582f6f7120dce0c4b3059819a41788db2`. `.build/u-boot/build-manifest.json` records the inputs and firmware hash. If you already have that revision in a local Git checkout, you can use its objects for the build.

```sh
python3 tools/build_uboot.py --source /path/to/your/u-boot --jobs 4
```

## Make a ZIP to share

```sh
make public-check
make source-release
```

Share `dist/uboot-pipa-source.zip` if you want to send the source. Private captures, test images and compiled firmware stay outside that archive.
