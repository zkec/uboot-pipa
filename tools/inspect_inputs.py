#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Inspect local pipa inputs without building, flashing or accessing a tablet.

The JSON report omits boot arguments and serial-number properties. Successful
format inspection is not a reviewed RAM plan or permission to boot an image.
"""
import argparse
import json
import os
from pathlib import Path
import stat
import struct
import sys

from common import Error, require, sha
from formats import MAX_BOOT_IMAGE, android_boot, validate_dtb
from layout import FB, initrd_range, tree_ranges


def read_local(path, limit):
    path = Path(path)
    require(stat.S_ISREG(path.stat().st_mode), 'Input must be a regular local file')
    with path.open('rb') as source:
        data = source.read(limit + 1)
    require(len(data) <= limit, 'Input exceeds supported size limit')
    return data


def describe_android(data):
    boot = android_boot(data)
    issues = []
    if boot.second:
        issues.append('The parser preserves the second-stage payload, but the menu builder does not support booting it.')
    return {
        'supported': not issues, 'unsupported_reasons': issues,
        'header_version': boot.version, 'header_bytes': boot.header_size,
        'page_bytes': boot.page_size, 'kernel_offset': boot.kernel_offset,
        'kernel_is_gzip': boot.compressed,
        'decoded_kernel_bytes': len(boot.kernel), 'kernel_image_extent': boot.extent,
        'kernel_entry_offset': boot.entry, 'sections': boot.sections,
        'embedded_ramdisk': bool(boot.ramdisk),
        'declared_gki_signature_will_be_removed': bool(boot.signature),
        'zero_partition_suffix_bytes': len(boot.trailer),
        'device_identity_established_by_boot_image': False,
    }


def describe_tree(data, *, native):
    if native:
        validate_dtb(data)
    props, banks, reservations, memory = tree_ranges(data, native=native)
    compatible = props.get(('/', 'compatible'), b'').split(b'\0')
    compatible = [value.decode('ascii', 'replace') for value in compatible if value]
    if native:
        require('xiaomi,pipa' in compatible, 'Native DTB must identify xiaomi,pipa')
    else:
        require(any(value in compatible for value in ('qcom,kona', 'qcom,sm8250', 'xiaomi,pipa')),
                'Android handoff DTB does not identify SM8250/pipa')
        require(props.get(('/', 'qcom,board-id')) == struct.pack('>II', 0x34, 0),
                'Android handoff board ID is not the expected pipa <0x34 0>')
        require(not any(path == '/chosen' and key in ('pipa,native-boot', 'sheng,native-boot')
                        for path, key in props),
                'This is a menu-generated Linux tree, not the original Android ABL handoff')
    initrd = initrd_range(props)
    raw = props[(memory, 'reg')]
    placeholders = [struct.unpack_from('>QQ', raw, i)[0]
                    for i in range(0, len(raw), 16)
                    if struct.unpack_from('>QQ', raw, i)[1] == 0]
    splash_paths = ('/reserved-memory/cont_splash_region@9c000000',
                    '/reserved-memory/cont-splash@9c000000')
    splash = [path for path in splash_paths
              if props.get((path, 'reg')) == struct.pack('>QQ', *FB)]
    issues = [] if splash else ['The named pipa splash reservation required by the builder is missing.']
    return {
        'supported': not issues, 'unsupported_reasons': issues,
        'role': 'native-linux' if native else 'android-handoff',
        'compatible': compatible,
        'memory_node': memory,
        'memory_banks': [{'start': a, 'size': n} for a, n in banks],
        'native_memory_placeholders': placeholders,
        'reservations': [{'start': a, 'size': n} for a, n in reservations],
        'identified_splash_nodes': splash,
        'initrd': {'start': initrd[0], 'size': initrd[1]} if initrd else None,
        'live_capture_provenance_verified': False,
    }


def inspect(android, android_dtb, linux_dtb):
    reports = {}
    for name, path, limit, describe in (
            ('android', android, MAX_BOOT_IMAGE, describe_android),
            ('android_dtb', android_dtb, 0x200000, lambda data: describe_tree(data, native=False)),
            ('linux_dtb', linux_dtb, 0x200000, lambda data: describe_tree(data, native=True))):
        result = {'input': str(Path(path)), 'supported': False}
        try:
            data = read_local(path, limit)
            result.update(file_bytes=len(data), sha256=sha(data))
            if name == 'android' and len(data) >= 44 and data[:8] == b'ANDROID!':
                result['header_version'] = struct.unpack_from('<I', data, 40)[0]
            result.update(describe(data))
        except (Error, OSError, ValueError, struct.error) as exc:
            result['unsupported_reasons'] = [str(exc)]
        reports[name] = result
    return {
        'schema': 1, 'device': 'pipa', 'purpose': 'local-input-inspection',
        'format_checks_passed': all(item['supported'] for item in reports.values()),
        'ready_for_hardware_boot': False, 'hardware_tested': False,
        'installation_supported': False, 'inputs': reports,
        'note': 'A reviewed RAM plan, exact firmware matching and hardware qualification are still required. A Linux runtime DT is not an Android handoff capture.',
    }


def write_private_json(path, report):
    """Create a new report only, never overwrite an input or another report."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as output:
        json.dump(report, output, indent=2)
        output.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--android', type=Path, required=True)
    parser.add_argument('--android-dtb', type=Path, required=True)
    parser.add_argument('--linux-dtb', type=Path, required=True)
    parser.add_argument('--output', type=Path, help='Optional new JSON file, created with permissions 0600')
    args = parser.parse_args()
    report = inspect(args.android, args.android_dtb, args.linux_dtb)
    if args.output:
        try:
            write_private_json(args.output, report)
        except OSError as exc:
            parser.exit(2, 'Cannot create new private report: ' + str(exc) + '\n')
    print(json.dumps(report, indent=2))
    return 0 if report['format_checks_passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
