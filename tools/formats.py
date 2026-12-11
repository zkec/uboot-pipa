# SPDX-License-Identifier: GPL-3.0-only
"""Strict parsers for the supported Android, ARM64 and initramfs formats."""
from dataclasses import dataclass
import gzip
import hashlib
import io
from pathlib import PurePosixPath
import struct
import zlib

from common import Error, require, sha

MAX_KERNEL = 0x6000000

def align(value, size):
    return (value + size - 1) // size * size

def gunzip(data, limit=MAX_KERNEL):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        out = stream.read(limit + 1)
    require(len(out) <= limit, 'Compressed input exceeds the supported size.')
    return out

def arm64_image(data, efi=False):
    """Decode exactly one ARM64 Image; an appended DTB is never discarded."""
    compressed = data.startswith(b'\x1f\x8b')
    if compressed:
        decoder = zlib.decompressobj(31)
        try:
            raw = decoder.decompress(data, MAX_KERNEL + 1)
        except zlib.error as exc:
            raise Error('Invalid gzip ARM64 Image.') from exc
        require(decoder.eof and len(raw) <= MAX_KERNEL,
                'Truncated or oversized gzip ARM64 Image.')
        require(not decoder.unused_data,
                'Appended DTB/data or concatenated gzip members are unsupported in an Android kernel; supply a plain Image or Image.gz.')
    else:
        raw = data
    require(64 <= len(raw) <= MAX_KERNEL, 'Unsupported kernel size.')
    require(raw[56:60] == b'ARM\x64', 'Expected a raw/gzip ARM64 Image, not another compression format or a boot image.')
    size = struct.unpack_from('<Q', raw, 16)[0]
    flags = struct.unpack_from('<Q', raw, 24)[0]
    require(64 <= size <= MAX_KERNEL and not flags & 1, 'Unsupported ARM64 image extent or endianness.')
    require(len(raw) <= size,
            'Kernel data extends past ARM64 image_size; appended DTBs or OEM payloads need explicit support.')
    if efi:
        require(raw[:2] == b'MZ', 'The Linux kernel must include its EFI stub (CONFIG_EFI_STUB).')
        pe = struct.unpack_from('<I', raw, 60)[0]
        require(pe + 96 <= len(raw) and raw[pe:pe+4] == b'PE\0\0', 'Invalid Linux PE/COFF header.')
        require(struct.unpack_from('<H', raw, pe+4)[0] == 0xaa64, 'Linux EFI machine must be ARM64.')
        require(struct.unpack_from('<H', raw, pe+24+68)[0] == 10, 'Linux EFI subsystem must be EFI application.')
    return raw, size, compressed


HEADER_SIZES = {0: 1632, 1: 1648, 2: 1660, 3: 1580, 4: 1584}
MAX_BOOT_IMAGE = 0x10000000
MAX_SECTION = 0x2000000


@dataclass(frozen=True)
class AndroidBoot:
    original: bytes
    header: bytes                 # Complete original header page.
    kernel: bytes                 # Decoded ARM64 kernel used by the wrapper.
    ramdisk: bytes                # Opaque Android ramdisk, unchanged on repack.
    version: int
    extent: int
    code1: int
    entry: int
    compressed: bool
    page_size: int
    header_size: int
    kernel_offset: int
    kernel_storage: bytes         # Kernel bytes as stored in the source image.
    second: bytes
    recovery_dtbo: bytes
    dtb: bytes
    signature: bytes              # v4 GKI signature; invalidated by wrapping.
    sections: dict                # File offset, byte count, advertised RAM address.
    kernel_addr: int | None
    ramdisk_addr: int | None
    second_addr: int | None
    tags_addr: int | None
    dtb_addr: int | None
    image_end: int                # End of declared, page-padded image sections.
    trailer: bytes


def _legacy_id(kernel, ramdisk, second, recovery_dtbo, dtb, version):
    """AOSP mkbootimg boot ID, including each little-endian component length."""
    digest = hashlib.sha1()
    parts = [kernel, ramdisk, second]
    if version >= 1:
        parts.append(recovery_dtbo)
    if version >= 2:
        parts.append(dtb)
    for part in parts:
        digest.update(part)
        digest.update(struct.pack('<I', len(part)))
    return digest.digest() + bytes(12)


def android_boot(data):
    """Read canonical Android boot v0-v4 without guessing OEM extensions.

    This is a format check, not device/firmware qualification. Modern companion
    vendor_boot/init_boot images stay outside this file. Nonzero undeclared
    trailers (including AVB footers) are rejected rather than silently dropped.
    The declared v4 GKI signature is recorded and explicitly removed on repack.
    Layout and boot-ID rules follow AOSP system/tools/mkbootimg/bootimg.h and
    mkbootimg.py, rather than a guessed vendor boot format.
    """
    require(48 <= len(data) <= MAX_BOOT_IMAGE and data[:8] == b'ANDROID!',
            'Expected a bounded Android boot.img.')
    version = struct.unpack_from('<I', data, 40)[0]
    require(version in HEADER_SIZES, 'Only canonical Android boot headers v0-v4 are supported; unknown OEM/legacy DT-size headers are refused.')
    hsize = HEADER_SIZES[version]
    page = struct.unpack_from('<I', data, 36)[0] if version <= 2 else 4096
    require(page in (2048, 4096, 8192, 16384) and len(data) >= page,
            'Unsupported or truncated Android header page.')
    require(not any(data[hsize:page]), 'Nonzero header padding/OEM extension is unsupported.')
    if version >= 3:
        require(struct.unpack_from('<I', data, 20)[0] == hsize,
                'Unexpected Android header size.')
        require(data[24:40] == bytes(16), 'Nonzero reserved Android header fields are unsupported.')
        ksize, rsize = struct.unpack_from('<II', data, 8)
        ssize = dsize = tsize = 0
        sigsize = struct.unpack_from('<I', data, 1580)[0] if version == 4 else 0
        kaddr = raddr = saddr = tags = daddr = None
        recovery_offset = 0
    else:
        ksize, kaddr, rsize, raddr, ssize, saddr, tags = struct.unpack_from('<7I', data, 8)
        tsize = struct.unpack_from('<I', data, 1632)[0] if version >= 1 else 0
        recovery_offset = struct.unpack_from('<Q', data, 1636)[0] if version >= 1 else 0
        if version >= 1:
            require(struct.unpack_from('<I', data, 1644)[0] == hsize,
                    'Unexpected legacy Android header size.')
        dsize = struct.unpack_from('<I', data, 1648)[0] if version == 2 else 0
        daddr = struct.unpack_from('<Q', data, 1652)[0] if version == 2 else None
        require(version != 2 or dsize > 0, 'Android boot v2 requires a declared DTB section.')
        sigsize = 0
    require(64 <= ksize <= MAX_KERNEL, 'Android kernel size exceeds the supported limit.')
    require(all(0 <= n <= MAX_SECTION for n in (rsize, ssize, tsize, dsize, sigsize)),
            'Android component exceeds the supported size limit.')
    sections, blobs, offset = {}, {}, page
    for name, size, address in (
            ('kernel', ksize, kaddr), ('ramdisk', rsize, raddr),
            ('second', ssize, saddr), ('recovery_dtbo', tsize, None),
            ('dtb', dsize, daddr), ('signature', sigsize, None)):
        if name == 'recovery_dtbo' and version >= 1:
            require(recovery_offset == (offset if tsize else 0),
                    'Noncanonical recovery DTBO offset; refusing gaps or overlapping sections.')
        require(offset + size <= len(data), 'Truncated Android ' + name + ' section.')
        padded_end = align(offset + size, page)
        require(padded_end <= len(data), 'Truncated Android ' + name + ' page padding.')
        require(not any(data[offset+size:padded_end]),
                'Nonzero Android ' + name + ' padding/OEM extension is unsupported.')
        sections[name] = {'offset': offset, 'size': size, 'address': address}
        blobs[name] = data[offset:offset+size]
        offset = padded_end
    trailer = data[offset:]
    if any(trailer):
        if len(data) >= 64 and data[-64:-60] == b'AVBf':
            raise Error('AVB-signed boot trailer is not supported by this unsigned RAM-test packager; keep the signed source backup and obtain a separately verified unsigned input.')
        raise Error('Unknown nonzero Android trailer/signature; refusing to discard or relocate it.')
    if version <= 2:
        original_id = data[576:608]
        expected_id = _legacy_id(blobs['kernel'], blobs['ramdisk'], blobs['second'],
                                 blobs['recovery_dtbo'], blobs['dtb'], version)
        require(original_id in (bytes(32), expected_id),
                'Legacy Android boot ID is neither zero nor the canonical SHA1; corrupt image or unknown OEM checksum.')
    kernel, extent, compressed = arm64_image(blobs['kernel'])
    require(not any(marker in kernel for marker in
                    (b'PIPA-EARLY-HALL', b'PIPA-UBOOT-MENU', b'SHENG-EARLY-HALL', b'SHENG-UBOOT-MENU')),
            'This is already a selector image. Supply the unwrapped Android boot.img.')
    code1 = struct.unpack_from('<I', kernel, 4)[0]
    require(code1 >> 26 == 5, 'Android header code1 is not the supported ARM64 B instruction.')
    imm = code1 & 0x3ffffff
    if imm & (1 << 25):
        imm -= 1 << 26
    entry = 4 + imm * 4
    require(64 <= entry < len(kernel), 'Android branch target is outside the original kernel.')
    require(extent % 4096 == 0 and extent < 0x8000000, 'Unsupported Android extent/alignment.')
    return AndroidBoot(original=data, header=data[:page], kernel=kernel,
        ramdisk=blobs['ramdisk'], version=version, extent=extent, code1=code1,
        entry=entry, compressed=compressed, page_size=page, header_size=hsize,
        kernel_offset=page, kernel_storage=blobs['kernel'], second=blobs['second'],
        recovery_dtbo=blobs['recovery_dtbo'], dtb=blobs['dtb'], signature=blobs['signature'],
        sections=sections, kernel_addr=kaddr, ramdisk_addr=raddr, second_addr=saddr,
        tags_addr=tags, dtb_addr=daddr, image_end=offset, trailer=trailer)


def repack_android(boot, wrapped_kernel):
    """Return an unsigned RAM-test image, preserving every non-kernel payload.

    The replacement kernel is deliberately stored raw for the ARM64 entry shim.
    A v4 GKI signature cannot authenticate modified content: its size is set to
    zero and the old signature omitted. AVB/OEM trailers were rejected by the
    parser. This function makes no signing or bootloader compatibility promise.
    """
    require(isinstance(boot, AndroidBoot), 'Expected a parsed AndroidBoot.')
    require(64 <= len(wrapped_kernel) <= MAX_KERNEL,
            'Replacement kernel exceeds supported size.')
    arm64_image(wrapped_kernel)
    require(not wrapped_kernel.startswith(b'\x1f\x8b'), 'The wrapper must be a raw ARM64 Image.')
    header = bytearray(boot.header)
    struct.pack_into('<I', header, 8, len(wrapped_kernel))
    if boot.version <= 2:
        header[576:608] = _legacy_id(wrapped_kernel, boot.ramdisk, boot.second,
                                    boot.recovery_dtbo, boot.dtb, boot.version)
        if boot.version >= 1:
            recovery_offset = boot.page_size + sum(align(len(part), boot.page_size)
                for part in (wrapped_kernel, boot.ramdisk, boot.second))
            struct.pack_into('<Q', header, 1636,
                             recovery_offset if boot.recovery_dtbo else 0)
    elif boot.version == 4:
        struct.pack_into('<I', header, 1580, 0)
    out = header
    for part in (wrapped_kernel, boot.ramdisk, boot.second, boot.recovery_dtbo, boot.dtb):
        out += part
        out += bytes(-len(out) % boot.page_size)
    require(len(out) <= MAX_BOOT_IMAGE, 'Repacked Android image exceeds size limit.')
    return bytes(out)

def validate_dtb(data):
    require(40 <= len(data) <= 0x200000, 'Invalid DTB size.')
    h = struct.unpack_from('>10I', data)
    require(h[0] == 0xd00dfeed and 40 <= h[1] <= len(data), 'Invalid DTB header.')
    require(h[1] == len(data), 'Trailing data or multiple DTBs are unsupported; supply exactly one pipa DTB.')
    total=h[1];pos=h[2];end=pos+h[9];strings=data[h[3]:h[3]+h[8]]
    require(40<=pos<end<=total and h[3]+h[8]<=total,'Invalid DTB block ranges.')
    depth=0;compatible=None;finished=False
    while pos+4<=end:
        tag=struct.unpack_from('>I',data,pos)[0];pos+=4
        if tag==1:
            nul=data.find(b'\0',pos,end)
            require(nul>=pos,'Unterminated DTB node.')
            pos=align(nul+1,4);depth+=1
        elif tag==2:
            depth-=1;require(depth>=0,'Unbalanced DTB nodes.')
        elif tag==3:
            require(pos+8<=end,'Truncated DTB property.')
            size,nameoff=struct.unpack_from('>II',data,pos);pos+=8
            require(nameoff<len(strings) and pos+size<=end,'Invalid DTB property bounds.')
            nul=strings.find(b'\0',nameoff)
            require(nul>=nameoff,'Unterminated DTB property name.')
            if depth==1 and strings[nameoff:nul]==b'compatible':
                compatible=data[pos:pos+size].split(b'\0')
            pos=align(pos+size,4)
        elif tag==4:
            pass
        elif tag==9:
            require(depth==0,'Unbalanced DTB tree.')
            finished=True;break
        else:
            raise Error('Unknown DTB structure tag.')
    require(finished and compatible and b'xiaomi,pipa' in compatible,'Device tree root does not identify xiaomi,pipa.')
    return data[:h[1]]

@dataclass
class CpioEntry:
    name: str
    fields: list
    data: bytes

def read_cpio(data):
    raw = gunzip(data, 0x8000000) if data.startswith(b'\x1f\x8b') else data
    entries, names, pos = [], set(), 0
    while pos + 110 <= len(raw):
        require(raw[pos:pos+6] == b'070701', 'Only uncompressed/gzip newc initramfs is supported.')
        fields = [int(raw[pos+6+i*8:pos+14+i*8], 16) for i in range(13)]
        n = fields[11]
        require(1 <= n <= 4096 and pos+110+n <= len(raw), 'Invalid cpio filename length.')
        encoded = raw[pos+110:pos+110+n]
        require(encoded[-1:] == b'\0', 'Unterminated cpio name.')
        name = encoded[:-1].decode()
        path = PurePosixPath(name)
        require(not path.is_absolute() and '..' not in path.parts and name not in names, 'Unsafe/duplicate cpio name.')
        names.add(name)
        pos = align(pos+110+n, 4)
        size = fields[6]
        require(size <= 0x8000000 and pos+size <= len(raw), 'Truncated cpio entry.')
        entries.append(CpioEntry(name, fields, raw[pos:pos+size]))
        pos = align(pos+size, 4)
        if name == 'TRAILER!!!':
            return entries
    raise Error('Missing cpio trailer.')

def write_cpio(entries):
    raw = bytearray()
    for inode, entry in enumerate(entries, 1):
        name = entry.name.encode() + b'\0'
        fields = list(entry.fields)
        fields[0], fields[6], fields[11] = inode, len(entry.data), len(name)
        raw += b'070701' + b''.join(f'{n:08x}'.encode() for n in fields) + name
        raw += bytes((-len(raw)) % 4)
        raw += entry.data
        raw += bytes((-len(raw)) % 4)
    raw += bytes((-len(raw)) % 512)
    return gzip.compress(raw, mtime=0)
