# SPDX-License-Identifier: GPL-3.0-only
import json
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
from common import Error
from collect_device import snapshot, ufs_inventory, write_capture
from inspect_inputs import describe_tree, inspect, read_local, write_private_json
from test_formats import fixture


def tree(*, native=False, placeholder=False):
    """Small self-contained DT fixture, independent of dtc and captured data."""
    u32 = lambda value: struct.pack('>I', value)
    reg = lambda address, size: struct.pack('>QQ', address, size)
    nodes = (
        {'#address-cells': u32(2), '#size-cells': u32(2),
         'compatible': b'xiaomi,pipa\0qcom,sm8250\0' if native else b'qcom,kona\0',
         'qcom,board-id': struct.pack('>II', 0x34, 0),
         'serial-number': b'PRIVATE_SERIAL_NEVER_PRINT\0'}, {
            'memory@80000000': ({'device_type': b'memory\0',
                                'reg': reg(0x80000000, 0 if placeholder else 0x80000000)}, {}),
            'chosen': ({'bootargs': b'PRIVATE_BOOTARGS_NEVER_PRINT\0',
                        'linux,initrd-start': struct.pack('>Q', 0xb6000000),
                        'linux,initrd-end': struct.pack('>Q', 0xb6100000)}, {}),
            'reserved-memory': ({'#address-cells': u32(2), '#size-cells': u32(2), 'ranges': b''}, {
                'cont-splash@9c000000': ({'reg': reg(0x9c000000, 0x2300000), 'no-map': b''}, {})})})
    strings, offsets, blocks = bytearray(), {}, bytearray()

    def pad():
        blocks.extend(bytes(-len(blocks) % 4))

    def emit(name, props, children):
        blocks.extend(u32(1) + name.encode() + b'\0')
        pad()
        for key, value in props.items():
            if key not in offsets:
                offsets[key] = len(strings)
                strings.extend(key.encode() + b'\0')
            blocks.extend(struct.pack('>III', 3, len(value), offsets[key]) + value)
            pad()
        for child, (child_props, grandchildren) in children.items():
            emit(child, child_props, grandchildren)
        blocks.extend(u32(2))

    emit('', *nodes)
    blocks.extend(u32(9))
    total = 56 + len(blocks) + len(strings)
    return struct.pack('>10I', 0xd00dfeed, total, 56, 56+len(blocks), 40,
                       17, 16, 0, len(strings), len(blocks)) + bytes(16) + bytes(blocks) + bytes(strings)


class InspectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.android = self.root/'android.img'
        self.ad = self.root/'android.dtb'
        self.ld = self.root/'linux.dtb'
        self.android.write_bytes(fixture(2))
        self.ad.write_bytes(tree())
        self.ld.write_bytes(tree(native=True, placeholder=True))

    def tearDown(self):
        self.temp.cleanup()

    def test_supported_formats_do_not_claim_hardware_success(self):
        report = inspect(self.android, self.ad, self.ld)
        self.assertTrue(report['format_checks_passed'])
        self.assertFalse(report['ready_for_hardware_boot'])
        self.assertFalse(report['hardware_tested'])
        self.assertFalse(report['installation_supported'])
        self.assertTrue(report['inputs']['android']['embedded_ramdisk'])
        self.assertEqual(report['inputs']['linux_dtb']['native_memory_placeholders'], [0x80000000])
        serialized = json.dumps(report)
        self.assertNotIn('PRIVATE_SERIAL', serialized)
        self.assertNotIn('PRIVATE_BOOTARGS', serialized)

    def test_all_input_failures_are_reported_without_aborting_other_checks(self):
        self.android.write_bytes(b'not an image')
        self.ad.write_bytes(b'not a tree')
        report = inspect(self.android, self.ad, self.ld)
        self.assertFalse(report['format_checks_passed'])
        self.assertTrue(report['inputs']['linux_dtb']['supported'])
        for key in ('android', 'android_dtb'):
            self.assertTrue(report['inputs'][key]['unsupported_reasons'])

    def test_format_parse_does_not_approve_second_stage(self):
        self.android.write_bytes(fixture(2, second=b'UNSUPPORTED SECOND'))
        report = inspect(self.android, self.ad, self.ld)
        self.assertFalse(report['inputs']['android']['supported'])
        self.assertIn('second-stage', report['inputs']['android']['unsupported_reasons'][0])

    def test_foreign_tree_and_android_memory_placeholder_rejected(self):
        for data, native in ((tree(native=True).replace(b'xiaomi,pipa', b'xiaomi,evil'), True),
                             (tree(placeholder=True), False)):
            with self.assertRaises(Error):
                describe_tree(data, native=native)

    def test_private_report_never_overwrites_existing_input(self):
        original = self.android.read_bytes()
        with self.assertRaises(FileExistsError):
            write_private_json(self.android, {'a': 1})
        self.assertEqual(self.android.read_bytes(), original)
        output = self.root/'report.json'
        write_private_json(output, {'a': 1})
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)

    def test_bounded_regular_file_read(self):
        with self.assertRaises(Error):
            read_local(self.root, 100)
        with self.assertRaises(Error):
            read_local(self.android, 100)

    def test_cli_exit_status_matches_inspection(self):
        command = [sys.executable, str(ROOT/'tools/inspect_inputs.py'),
                   '--android', str(self.android), '--android-dtb', str(self.ad),
                   '--linux-dtb', str(self.ld)]
        passed = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertTrue(json.loads(passed.stdout)['format_checks_passed'])
        self.android.write_bytes(b'invalid')
        failed = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(failed.returncode, 1)
        self.assertFalse(json.loads(failed.stdout)['format_checks_passed'])


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.sys = self.root/'sys'
        self.proc = self.root/'proc'
        (self.proc/'device-tree').mkdir(parents=True)
        (self.proc/'device-tree/compatible').write_bytes(b'xiaomi,pipa\0qcom,sm8250\0')
        (self.proc/'meminfo').write_text('MemTotal:       7770000 kB\n')
        (self.sys/'firmware').mkdir(parents=True)
        (self.sys/'firmware/fdt').write_bytes(tree(native=True))
        (self.sys/'class/block').mkdir(parents=True)
        controller = self.sys/'devices/platform/NEWADDRESS.ufshc'
        (controller/'attributes').mkdir(parents=True)
        (controller/'attributes/boot_lun_enabled').write_text('0x01\n')
        disk = controller/'host5/target5:0:0/5:0:0:0/block/sdh'
        (disk/'queue').mkdir(parents=True)
        (disk/'queue/logical_block_size').write_text('4096\n')
        (disk/'size').write_text('1000000\n')
        (disk/'uevent').write_text('DEVTYPE=disk\nDEVNAME=sdh\nSERIAL=PRIVATE_NEVER_PRINT\n')
        (disk/'serial').write_text('PRIVATE_NEVER_PRINT')
        part = disk/'sdh27'
        part.mkdir()
        (part/'size').write_text('131072\n')
        (part/'start').write_text('32768\n')
        (part/'uevent').write_text('DEVTYPE=partition\nDEVNAME=sdh27\nPARTNAME=boot_a\nPARTUUID=synthetic-test-id\n')
        usb = self.sys/'devices/platform/usb7/block/sda'
        usb.mkdir(parents=True)
        (usb/'uevent').write_text('DEVTYPE=disk\nDEVNAME=sda\n')
        for name, real in (('sdh', disk), ('sdh27', part), ('sda', usb)):
            (self.sys/'class/block'/name).symlink_to(real, target_is_directory=True)

    def tearDown(self):
        self.temp.cleanup()

    def capture(self):
        return snapshot(self.sys, self.proc, machine='aarch64', release='synthetic-test-kernel')

    def test_discovers_only_ufs_ancestry_without_six_disk_assumption(self):
        report, dtb = self.capture()
        devices = report['storage']['devices']
        self.assertEqual({item['kernel_name'] for item in devices}, {'sdh', 'sdh27'})
        self.assertEqual(report['storage']['controllers'][0]['boot_lun_enabled'], 1)
        part = next(item for item in devices if item['kind'] == 'partition')
        self.assertEqual(part['bytes'], 131072*512)
        self.assertEqual(part['start_bytes'], 32768*512)
        self.assertEqual(part['logical_block_size'], 4096)
        self.assertFalse(report['block_devices_opened'])
        self.assertFalse(report['dtb_is_android_handoff'])
        self.assertNotIn('PRIVATE_NEVER_PRINT', json.dumps(report))
        self.assertEqual(dtb, (self.sys/'firmware/fdt').read_bytes())

    def test_foreign_device_and_uefi_are_rejected_before_output(self):
        (self.proc/'device-tree/compatible').write_bytes(b'xiaomi,sheng\0')
        with self.assertRaisesRegex(Error, 'not xiaomi,pipa'):
            self.capture()
        (self.proc/'device-tree/compatible').write_bytes(b'xiaomi,pipa\0')
        (self.sys/'firmware/efi').mkdir()
        with self.assertRaisesRegex(Error, 'not a UEFI'):
            self.capture()

    def test_output_is_new_private_directory_and_files(self):
        report, dtb = self.capture()
        output = self.root/'capture'
        write_capture(output, report, dtb)
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o700)
        self.assertEqual({p.name for p in output.iterdir()}, {'native-live.dtb', 'inventory.json'})
        for item in output.iterdir():
            self.assertEqual(stat.S_IMODE(item.stat().st_mode), 0o600)
        with self.assertRaises(FileExistsError):
            write_capture(output, report, dtb)

    def test_missing_ufs_reports_limitation_instead_of_guessing(self):
        for link in (self.sys/'class/block').iterdir():
            link.unlink()
        inventory = ufs_inventory(self.sys)
        self.assertFalse(inventory['devices'])
        self.assertTrue(inventory['issues'])


if __name__ == '__main__':
    unittest.main()
