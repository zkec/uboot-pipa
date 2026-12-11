# SPDX-License-Identifier: GPL-3.0-only
"""Synthetic Android containers; no captured firmware or personal data."""
import gzip
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from common import Error
from formats import (AndroidBoot, CpioEntry, android_boot, arm64_image,
                     repack_android, validate_dtb, write_cpio)
from extract_linux import extract


def padded(data, page):
    return data + bytes(-len(data) % page)


def image(extent=4096):
    out = bytearray(512)
    struct.pack_into('<I', out, 4, 0x1400000f)  # B from byte 4 to byte 64.
    struct.pack_into('<Q', out, 16, extent)
    out[56:60] = b'ARM\x64'
    out[128:128+24] = b'Linux version test-pipa\0\0'
    return bytes(out)


def pipa_dtb(compatible=b'xiaomi,pipa\0'):
    names = b'compatible\0'
    block = struct.pack('>I', 1) + bytes(4)
    block += struct.pack('>III', 3, len(compatible), 0)
    block += padded(compatible, 4)
    block += struct.pack('>II', 2, 9)
    total = 56 + len(block) + len(names)
    return struct.pack('>10I', 0xd00dfeed, total, 56, 56+len(block), 40,
                       17, 16, 0, len(names), len(block)) + bytes(16) + block + names


def fixture(version, *, page=4096, kernel=None, ramdisk=b'ANDROID-RAMDISK',
            second=b'', recovery=b'', dtb=None, signature=b'', zero_id=False):
    """Independent canonical container writer following AOSP bootimg.h."""
    kernel = image() if kernel is None else kernel
    page = page if version < 3 else 4096
    header = bytearray(page)
    header[:8] = b'ANDROID!'
    struct.pack_into('<I', header, 40, version)
    if version < 3:
        struct.pack_into('<8I', header, 8, len(kernel), 0x80080000,
            len(ramdisk), 0x88000000, len(second), 0x89000000,
            0x80000100, page)
        struct.pack_into('<I', header, 44, 0x12345678)
        header[48:53] = b'pipa\0'
        header[64:76] = b'console=tty0'
        if version >= 1:
            roff = page + sum(len(padded(x, page)) for x in (kernel, ramdisk, second))
            struct.pack_into('<IQI', header, 1632, len(recovery),
                             roff if recovery else 0, 1648 if version == 1 else 1660)
        if version == 2:
            dtb = pipa_dtb() if dtb is None else dtb
            struct.pack_into('<IQ', header, 1648, len(dtb), 0x8a000000)
        else:
            dtb = b''
        if not zero_id:
            checksum = hashlib.sha1()
            components = [kernel, ramdisk, second]
            if version >= 1:
                components.append(recovery)
            if version == 2:
                components.append(dtb)
            for part in components:
                checksum.update(part + len(part).to_bytes(4, 'little'))
            header[576:596] = checksum.digest()
    else:
        dtb = b''
        struct.pack_into('<4I', header, 8, len(kernel), len(ramdisk),
                         0x12345678, 1580 if version == 3 else 1584)
        header[44:56] = b'console=tty0'
        if version == 4:
            struct.pack_into('<I', header, 1580, len(signature))
    return bytes(header) + b''.join(padded(x, page) for x in
        (kernel, ramdisk, second, recovery if version in (1, 2) else b'', dtb,
         signature if version == 4 else b''))


class AndroidFormatTests(unittest.TestCase):
    def test_all_versions_keep_embedded_ramdisk(self):
        for version in range(5):
            with self.subTest(version=version):
                source = fixture(version)
                parsed = android_boot(source)
                self.assertIsInstance(parsed, AndroidBoot)
                self.assertEqual(parsed.ramdisk, b'ANDROID-RAMDISK')
                self.assertEqual(parsed.kernel_offset, parsed.page_size)
                self.assertEqual(repack_android(parsed, parsed.kernel), source)

    def test_legacy_page_sizes_and_address_metadata(self):
        for version in range(3):
            for page in (2048, 4096, 8192, 16384):
                with self.subTest(version=version, page=page):
                    parsed = android_boot(fixture(version, page=page))
                    self.assertEqual(parsed.kernel_addr, 0x80080000)
                    self.assertEqual(parsed.sections['ramdisk']['address'], 0x88000000)
                    self.assertEqual(parsed.tags_addr, 0x80000100)
                    self.assertEqual(parsed.page_size, page)

    def test_larger_kernel_repositions_every_declared_component(self):
        original = fixture(2, page=2048, second=b'SECOND'*901,
                           recovery=b'RECOVERY-DTBO'*611, dtb=pipa_dtb())
        parsed = android_boot(original)
        replacement = image(12288) + bytes(9000)
        result = repack_android(parsed, replacement)
        changed = android_boot(result)
        for name in ('ramdisk', 'second', 'recovery_dtbo', 'dtb'):
            self.assertEqual(getattr(changed, name), getattr(parsed, name))
            self.assertGreater(changed.sections[name]['offset'], parsed.sections[name]['offset'])
        self.assertEqual(changed.kernel, replacement)
        self.assertEqual(struct.unpack_from('<Q', result, 1636)[0],
                         changed.sections['recovery_dtbo']['offset'])
        # Check fields not permitted to change, including OS version/name/cmdline.
        for a, b in ((12, 576), (608, 1636), (1644, 2048)):
            self.assertEqual(result[a:b], original[a:b])
        self.assertNotEqual(result[576:608], original[576:608])

    def test_gzip_kernel_repacked_compressed_with_recomputed_id(self):
        source = fixture(2, kernel=gzip.compress(image(), mtime=0))
        parsed = android_boot(source)
        self.assertTrue(parsed.compressed)
        self.assertNotEqual(parsed.kernel_storage, parsed.kernel)
        rebuilt = android_boot(repack_android(parsed, parsed.kernel))
        self.assertTrue(rebuilt.compressed)
        self.assertEqual(rebuilt.kernel, image())
        self.assertEqual(rebuilt.ramdisk, parsed.ramdisk)

    def test_zero_legacy_id_is_accepted_then_regenerated(self):
        parsed = android_boot(fixture(1, zero_id=True))
        out = repack_android(parsed, parsed.kernel)
        self.assertNotEqual(out[576:608], bytes(32))
        android_boot(out)  # Validates its canonical component checksum.

    def test_corrupt_legacy_checksum_rejected(self):
        damaged = bytearray(fixture(2))
        damaged[576] ^= 0x80
        with self.assertRaisesRegex(Error, 'SHA1'):
            android_boot(damaged)

    def test_v4_signature_is_explicitly_removed(self):
        source = fixture(4, signature=b'GKI-SIGNATURE'*313)
        parsed = android_boot(source)
        self.assertTrue(parsed.signature)
        out = repack_android(parsed, parsed.kernel)
        self.assertEqual(struct.unpack_from('<I', out, 1580)[0], 0)
        self.assertEqual(android_boot(out).signature, b'')
        self.assertEqual(android_boot(out).ramdisk, parsed.ramdisk)
        self.assertNotIn(b'GKI-SIGNATURE', out)

    def test_zero_partition_suffix_preserved_as_source_metadata(self):
        source = fixture(0) + bytes(65536)
        parsed = android_boot(source)
        self.assertEqual(parsed.original, source)
        self.assertEqual(parsed.trailer, bytes(65536))
        self.assertEqual(len(repack_android(parsed, parsed.kernel)), parsed.image_end)

    def test_undeclared_trailers_rejected(self):
        for suffix, message in ((b'OEM-SIGNATURE', 'trailer'),
                                (b'AVBf'+bytes(60), 'AVB')):
            with self.subTest(message=message), self.assertRaisesRegex(Error, message):
                android_boot(fixture(4) + suffix)

    def test_recovery_dtbo_offset_cannot_alias_kernel(self):
        damaged = bytearray(fixture(2, recovery=b'overlay'))
        struct.pack_into('<Q', damaged, 1636, 4096)
        with self.assertRaisesRegex(Error, 'DTBO offset'):
            android_boot(damaged)

    def test_declared_section_truncation_and_size_limit(self):
        for damaged in (fixture(2)[:-1], fixture(4, signature=b'signed')[:-4096]):
            with self.assertRaisesRegex(Error, 'Truncated'):
                android_boot(damaged)
        damaged = bytearray(fixture(3))
        struct.pack_into('<I', damaged, 12, 0xffffffff)
        with self.assertRaisesRegex(Error, 'size limit'):
            android_boot(damaged)

    def test_reserved_fields_padding_and_unknown_version_rejected(self):
        for offset, expected in ((24, 'reserved'), (2000, 'padding'), (40, 'v0-v4')):
            damaged = bytearray(fixture(3))
            damaged[offset] = 9
            with self.subTest(offset=offset), self.assertRaisesRegex(Error, expected):
                android_boot(damaged)
        damaged = bytearray(fixture(3))
        damaged[4096+513] = 1
        with self.assertRaisesRegex(Error, 'padding'):
            android_boot(damaged)

    def test_appended_and_concatenated_kernel_data_rejected(self):
        for kernel in (gzip.compress(image())+pipa_dtb(),
                       gzip.compress(image())+gzip.compress(b'extra'),
                       image()+bytes(4096)+pipa_dtb()):
            with self.subTest(size=len(kernel)), self.assertRaisesRegex(Error, '[Aa]ppended|past'):
                android_boot(fixture(3, kernel=kernel))

    def test_direct_packaging_accepts_untouched_nonbranch_code1(self):
        kernel = bytearray(image())
        # A valid entry can branch from code0 and leave a NOP at code1.
        struct.pack_into('<II', kernel, 0, 0x14000010, 0xd503201f)
        self.assertEqual(android_boot(fixture(3, kernel=kernel)).kernel, kernel)

    def test_unknown_compression_rejected(self):
        with self.assertRaisesRegex(Error, 'ARM64 Image'):
            android_boot(fixture(3, kernel=b'\x04\x22\x4d\x18'+bytes(100)))

    def test_nested_direct_bundle_rejected_even_when_compressed(self):
        raw = bytearray(image(0x400000))
        raw.extend(bytes(0x300000 - len(raw)))
        raw.extend(b'PIPADIR2')
        source = fixture(3, kernel=gzip.compress(raw, mtime=0))
        with self.assertRaisesRegex(Error, 'already a selector'):
            android_boot(source)
        self.assertEqual(android_boot(source, allow_menu=True).kernel, raw)

    def test_nested_sheng_or_pipa_wrapper_rejected(self):
        for marker in (b'SHENG-UBOOT-MENU', b'PIPA-UBOOT-MENU'):
            kernel = bytearray(image())
            kernel[200:200+len(marker)] = marker
            with self.assertRaisesRegex(Error, 'already a selector'):
                android_boot(fixture(3, kernel=kernel))


class NativeExtractionTests(unittest.TestCase):
    @staticmethod
    def initramfs():
        fields = [0]*13
        fields[1] = 0o100755
        return write_cpio([CpioEntry('init', fields, b'#!/bin/sh\n'),
                           CpioEntry('TRAILER!!!', [0]*13, b'')])

    def test_extract_native_pipa_preserves_initramfs_and_cmdline(self):
        initrd = self.initramfs()
        source = bytearray(fixture(0, page=2048,
            kernel=gzip.compress(image())+pipa_dtb(), ramdisk=initrd))
        source[64:576] = b'a'*511 + b'\0'
        source[608:613] = b'extra'
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)/'linux'
            extract(source, out)
            self.assertEqual((out/'initramfs.gz').read_bytes(), initrd)
            self.assertEqual(gzip.decompress((out/'Image.gz').read_bytes()), image())
            self.assertEqual((out/'linux.dtb').read_bytes(), pipa_dtb())
            self.assertEqual((out/'cmdline.txt').read_text(), 'a'*511+'extra\n')

    def test_extraction_rejects_foreign_or_multiple_dtb(self):
        for suffix in (pipa_dtb(b'xiaomi,sheng\0'), pipa_dtb()+pipa_dtb()):
            source = fixture(0, kernel=gzip.compress(image())+suffix,
                             ramdisk=self.initramfs())
            with tempfile.TemporaryDirectory() as temp, self.assertRaises(Error):
                extract(source, Path(temp)/'linux')

    def test_extraction_never_drops_second_stage_or_trailer(self):
        options = dict(kernel=gzip.compress(image())+pipa_dtb(), ramdisk=self.initramfs())
        for source in (fixture(0, second=b'firmware', **options),
                       fixture(0, **options)+b'unknown'):
            with tempfile.TemporaryDirectory() as temp, self.assertRaises(Error):
                extract(source, Path(temp)/'linux')


if __name__ == '__main__':
    unittest.main()
