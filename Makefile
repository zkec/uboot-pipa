# SPDX-License-Identifier: GPL-3.0-only
PYTHON ?= python3
QA_PYTHON ?= .venv/bin/python
JOBS ?= 4
FIXTURE_DIR ?= .build/esp-synthetic
SYNTHETIC_OUT ?= .build/esp-synthetic-menu

.PHONY: test build synthetic-check preview public-check source-release

test:
	$(PYTHON) -m unittest discover -s tests -v

build:
	$(PYTHON) tools/build_uboot.py --jobs $(JOBS)

# Fake inputs and fake kernels for host emulation only. Never boot this image.
synthetic-check:
	$(PYTHON) tools/make_test_inputs.py --output $(FIXTURE_DIR)
	$(PYTHON) tools/build_menu.py --android $(FIXTURE_DIR)/android.img \
	  --android-dtb $(FIXTURE_DIR)/android-handoff.dtb --board-dtb $(FIXTURE_DIR)/linux/linux.dtb \
	  --layout $(FIXTURE_DIR)/layout.json --boot-capacity 0x8000000 \
	  --output $(SYNTHETIC_OUT)
	$(QA_PYTHON) tools/verify_arm64.py --directory $(SYNTHETIC_OUT)
	$(QA_PYTHON) tools/verify_esp_clocks.py

preview:
	mkdir -p .build/preview
	$(CC) -O2 -Wall -Wextra tools/preview.c -o .build/preview/menu-preview
	.build/preview/menu-preview 720 1152 0 > .build/preview/menu.ppm

public-check:
	$(PYTHON) tools/check_public.py

source-release:
	$(PYTHON) tools/make_source_release.py
