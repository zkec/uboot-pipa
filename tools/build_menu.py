#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Package a direct ABL → U-Boot menu from private pipa firmware for the internal EFI System Partition."""
import argparse
import json
from pathlib import Path
import struct

from common import ROOT, require, sha
from esp_board import validate_storage_tree
from fdt import prepare_control, properties
from formats import MAX_KERNEL, align, android_boot, arm64_image, repack_android, validate_dtb
from layout import DT_BYTES, initrd_range, parse_plan, tree_ranges, validate

# Wire format shared with the early Qualcomm U-Boot board code. U-Boot text,
# relocation records, BSS and initial stack all fit below the directory.
DIRECTORY_OFFSET = 0x300000
MAGIC = b'PIPAESP1'
FIELDS = (
    'total_size', 'android_load', 'android_offset', 'android_bytes', 'android_extent',
    'control_offset', 'control_bytes', 'reference_offset', 'reference_bytes',
    'control_dtb', 'linux_dtb', 'uboot_arena_start', 'uboot_arena_size',
    'android_requires_initrd',
)
DIRECTORY = struct.Struct('<8s14Q32s')
BUILDDIR = ROOT / '.build/u-boot-esp'
PAGE = 0x1000
BLOCK = 0x200000


def read_uboot(path):
    data = path.read_bytes()
    manifest = json.loads((BUILDDIR / 'build-manifest.json').read_text())
    require(manifest.get('device') == 'pipa' and manifest.get('esp_bundle_version') == 1 and
            manifest.get('pipa_efi_identity_mmu') is True,
            'Rebuild U-Boot with the pipa direct-entry integration')
    require(sha(data) == manifest['u_boot_sha256'], 'U-Boot image differs from its build manifest')
    _, extent, compressed = arm64_image(data)
    require(not compressed and struct.unpack_from('<Q', data, 8)[0] == 0 and
            extent <= DIRECTORY_OFFSET, 'U-Boot early stack/BSS or image overlaps the bundle directory')
    return data


def build_bundle(uboot, stock, layout, control, reference):
    text_offset = struct.unpack_from('<Q', stock.kernel, 8)[0]
    require(text_offset <= layout['android_load'] and layout['android_load'] % BLOCK == text_offset % BLOCK,
            'Android load address does not match its ARM64 text_offset')
    require(not stock.kernel_addr or stock.kernel_addr == layout['android_load'],
            'Legacy boot header kernel address differs from reviewed Android load address')
    require(len(control) <= DT_BYTES - 0x10000, 'Control DTB is too large for runtime fixups')

    parts = (('control', control), ('reference', reference), ('android', stock.kernel))
    fields = dict(layout, android_extent=stock.extent,
                  android_requires_initrd=int(bool(stock.ramdisk) or initrd_range(properties(reference)) is not None))
    position = DIRECTORY_OFFSET + DIRECTORY.size
    for name, data in parts:
        position = align(position, PAGE)
        fields[name + '_offset'] = position
        fields[name + '_bytes'] = len(data)
        position += len(data)

    size = align(max(position, stock.extent), BLOCK)
    require(size <= MAX_KERNEL, 'Direct image exceeds the supported 96 MiB kernel extent')
    fields['total_size'] = size
    bundle = bytearray(size)
    bundle[:len(uboot)] = uboot
    # Adjust only load metadata in U-Boot's ARM64 Image header. Both entry
    # instructions remain as linked. Android's own full header stays untouched.
    struct.pack_into('<QQ', bundle, 8, text_offset, size)
    DIRECTORY.pack_into(bundle, DIRECTORY_OFFSET, MAGIC, *(fields[key] for key in FIELDS),
                        bytes.fromhex(sha(stock.kernel)))
    for name, data in parts:
        offset = fields[name + '_offset']
        bundle[offset:offset + len(data)] = data
    return bytes(bundle), {key: fields[key] for key in FIELDS}


def build(args):
    output = args.output.resolve()
    require(not output.exists(), 'Output directory must not already exist')
    output.mkdir(mode=0o700, parents=True)
    work = output / 'build'
    work.mkdir()
    stock = android_boot(args.android.read_bytes())
    require(not stock.second, 'Second-stage Android payloads are not qualified for this menu')
    require(4096 <= args.boot_capacity <= 0x10000000 and args.boot_capacity % PAGE == 0,
            'Invalid boot partition capacity')
    reference = args.android_dtb.read_bytes()
    android_props, _, _, _ = tree_ranges(reference)
    require(not any(('/chosen', key) in android_props for key in ('pipa,native-boot', 'sheng,native-boot')),
            'An Android ABL handoff is required, not a menu-generated Linux device tree')
    require(len(reference) == struct.unpack_from('>I', reference, 4)[0] and
            len(reference) <= DT_BYTES - PAGE, 'Expected one bounded Android handoff DTB')
    plan = json.loads(args.layout.read_text())
    layout = parse_plan(plan)
    uboot = read_uboot(args.u_boot)

    source_dtb = validate_dtb(args.board_dtb.read_bytes())
    validate_storage_tree(source_dtb)
    control = prepare_control(source_dtb, work, BUILDDIR / 'scripts/dtc/dtc', layout, reference)
    bundle, fields = build_bundle(uboot, stock, layout, control, reference)
    validate(plan, reference, source_dtb, len(bundle))
    image = repack_android(stock, bundle)
    require(len(image) <= args.boot_capacity, 'Combined image exceeds the supplied boot partition capacity')

    # Unpack the actual deliverable with the same checks as an original boot.img.
    result = android_boot(image, allow_menu=True)
    require(result.kernel == bundle and result.compressed == stock.compressed and
            result.ramdisk == stock.ramdisk and result.dtb == stock.dtb and
            result.recovery_dtbo == stock.recovery_dtbo, 'Repacked Android container did not round-trip')
    for name, data in (('u-boot.bin', uboot), ('reference.dtb', reference)):
        (work / name).write_bytes(data)
    (output / 'selector.img').write_bytes(image)
    synthetic = b'SYNTHETIC_DO_NOT_BOOT' in reference or b'Linux version synthetic-' in stock.kernel
    if synthetic:
        (output / 'DO-NOT-BOOT.txt').write_text('Synthetic host-test fixture. Never boot or flash this image.\n')
    report = dict(schema=3, device='pipa', synthetic=synthetic, boot_mode='internal-esp-experimental',
                  uefi_loader=True, installation_supported=False, ram_only=True,
                  image_sha256=sha(image), image_bytes=len(image), kernel_offset=stock.kernel_offset,
                  boot_capacity=args.boot_capacity, layout=layout, bundle=fields,
                  directory_offset=DIRECTORY_OFFSET, wrapped_kernel_bytes=len(bundle),
                  android_signature_valid=False, android_gki_signature_removed=bool(stock.signature),
                  android_header_version=stock.version, original_android_boot_sha256=sha(stock.original),
                  original_android_kernel_sha256=sha(stock.kernel), original_kernel_bytes=len(stock.kernel),
                  original_image_size=stock.extent, android_ramdisk_sha256=sha(stock.ramdisk),
                  android_kernel_was_gzip=stock.compressed, board_dtb_sha256=sha(source_dtb),
                  u_boot_sha256=sha(uboot),
                  control_dtb_sha256=sha(control), hardware_tested=False,
                  requires_matching_android_companions=True, requires_installed_updater=False,
                  android_handoff_dtb_sha256=sha(reference), ram_plan_sha256=sha(args.layout.read_bytes()),
                  slot_switch_enabled=False, efi_fallback='/EFI/BOOT/BOOTAA64.EFI',
                  variable_store='/ubootefi.var')
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    (output / 'selector.img.sha256').write_text(report['image_sha256'] + '  selector.img\n')
    print(json.dumps({k: report[k] for k in ('image_sha256', 'image_bytes', 'boot_mode', 'ram_only')}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--android', type=Path, required=True, help='Exact stock Android boot.img for this firmware')
    parser.add_argument('--android-dtb', type=Path, required=True, help='Live handoff DTB captured from Android')
    parser.add_argument('--layout', type=Path, required=True, help='Reviewed physical RAM plan for this tablet')
    parser.add_argument('--boot-capacity', type=lambda s: int(s, 0), required=True, help='Boot partition size in bytes')
    parser.add_argument('--board-dtb', type=Path, required=True, help='Matching pipa hardware DTB with its UFS controller and PHY')
    parser.add_argument('--u-boot', type=Path, default=BUILDDIR / 'u-boot-nodtb.bin')
    parser.add_argument('--output', type=Path, default=ROOT / '.build/esp-menu')
    build(parser.parse_args())
