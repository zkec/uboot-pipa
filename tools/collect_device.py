#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Read native pipa Linux identity, live DT and UFS sysfs inventory.

No block device is opened, no firmware image is dumped, and no slot or setting
is changed. Only a new private output directory is written. This Linux DT is
not a substitute for the separate live Android ABL handoff needed to build.
Run without sudo first; access to /sys/firmware/fdt may require sudo.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import sys

from common import Error, require, sha
from formats import validate_dtb


def read_bounded(path, limit):
    with Path(path).open('rb') as source:
        data = source.read(limit + 1)
    require(len(data) <= limit, 'Unexpectedly large sysfs/proc input: ' + str(path))
    return data


def text(path):
    return read_bounded(path, 65536).decode('utf-8', 'replace').strip()


def number(path):
    value = text(path)
    require(re.fullmatch(r'(?:0[xX][0-9a-fA-F]+|[0-9]+)', value), 'Invalid numeric sysfs attribute: ' + str(path))
    return int(value, 16) if value.lower().startswith('0x') else int(value)


def ufs_parent(block_path):
    """Find the owning controller by real ancestry, never by sdX name/count."""
    for candidate in (block_path, *block_path.parents):
        if candidate.name.endswith('.ufshc') or candidate.name.startswith('ufs@'):
            return candidate
        driver = candidate / 'driver'
        if driver.is_symlink() and driver.resolve().name in ('ufshcd', 'ufshcd-qcom', 'ufshcd-platform'):
            return candidate
    return None


def ufs_inventory(sys_root):
    entries, controllers, issues = [], {}, []
    block_class = sys_root / 'class/block'
    if not block_class.is_dir():
        return {'controllers': [], 'devices': [], 'issues': ['No block-device sysfs class is available.']}
    for link in sorted(block_class.iterdir()):
        real = link.resolve()
        controller = ufs_parent(real)
        if controller is None:
            continue
        key = str(controller)
        if key not in controllers:
            info = {'name': controller.name, 'sysfs_path': key}
            attribute = controller / 'attributes/boot_lun_enabled'
            if attribute.exists():
                try:
                    info['boot_lun_enabled'] = number(attribute)
                except (OSError, Error) as exc:
                    issues.append(str(exc))
            controllers[key] = info
        try:
            fields = dict(line.split('=', 1) for line in text(real/'uevent').splitlines() if '=' in line)
            kind = fields.get('DEVTYPE')
            require(kind in ('disk', 'partition'), 'Unknown UFS sysfs device type: ' + link.name)
            info = {'kernel_name': link.name, 'kind': kind, 'controller': key,
                    'bytes': number(real/'size') * 512}
            for ancestor in (real, *real.parents):
                block_size = ancestor/'queue/logical_block_size'
                if block_size.exists():
                    info['logical_block_size'] = number(block_size)
                    break
                if ancestor == controller:
                    break
            if kind == 'partition':
                info['start_bytes'] = number(real/'start') * 512
                for source, target in (('PARTNAME', 'partition_name'), ('PARTUUID', 'partition_uuid')):
                    if source in fields:
                        info[target] = fields[source]
            # Do not copy arbitrary uevent fields, WWIDs, serial or model strings.
            entries.append(info)
        except (OSError, Error) as exc:
            issues.append(str(exc))
    if not entries:
        issues.append('No UFS block devices were identified; no guessed controller or disk layout was used.')
    return {'controllers': list(controllers.values()), 'devices': entries, 'issues': issues}


def snapshot(sys_root=Path('/sys'), proc_root=Path('/proc'), *, machine=None, release=None):
    sys_root, proc_root = Path(sys_root), Path(proc_root)
    require((machine or platform.machine()) == 'aarch64', 'Run this collector in native ARM64 Linux on pipa')
    require(not (sys_root/'firmware/efi').exists(), 'Use native Linux, not a UEFI Linux boot')
    compatible = read_bounded(proc_root/'device-tree/compatible', 4096).split(b'\0')
    require(b'xiaomi,pipa' in compatible, 'This device is not xiaomi,pipa')
    try:
        dtb = read_bounded(sys_root/'firmware/fdt', 0x200000)
    except PermissionError as exc:
        raise Error('Cannot read /sys/firmware/fdt. Retry this read-only collector with sudo.') from exc
    validate_dtb(dtb)
    memory_kib = None
    for line in text(proc_root/'meminfo').splitlines():
        match = re.fullmatch(r'MemTotal:\s+([0-9]+)\s+kB', line)
        if match:
            memory_kib = int(match.group(1))
    report = {
        'schema': 1, 'device': 'pipa', 'purpose': 'read-only-native-linux-inventory',
        'kernel_release': release or platform.release(), 'mem_total_kib': memory_kib,
        'dtb_file': 'native-live.dtb', 'dtb_sha256': sha(dtb), 'dtb_bytes': len(dtb),
        'dtb_is_android_handoff': False,
        'storage': ufs_inventory(sys_root),
        'firmware_images_read': False, 'block_devices_opened': False,
        'boot_storage_written': False, 'slots_changed': False,
        'note': 'Keep this directory private. It contains the actual Linux runtime DT and partition identifiers. Obtain Android ABL handoff evidence separately.',
    }
    return report, dtb


def write_capture(output, report, dtb):
    output = Path(output)
    output.mkdir(mode=0o700)  # A pre-existing path, including a symlink, is refused.
    for name, data in (
            ('native-live.dtb', dtb),
            ('inventory.json', (json.dumps(report, indent=2)+'\n').encode())):
        fd = os.open(output/name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as destination:
            destination.write(data)
            destination.flush()
            os.fsync(destination.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New private directory; its parent must already exist')
    args = parser.parse_args()
    try:
        report, dtb = snapshot()
        write_capture(args.output, report, dtb)
    except (Error, OSError) as exc:
        parser.exit(1, 'Collection stopped: ' + str(exc) + '\n')
    print('Saved native Linux DT and read-only inventory to ' + str(args.output))
    print('This is not the Android ABL handoff DT. No firmware images were read; no boot storage or slot settings were changed.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
