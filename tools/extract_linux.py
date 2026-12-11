#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Extract a known-working pipa native v0 boot image with Image.gz + DTB.

This does not reinterpret stock Android Image.gz-dtb inputs. The source must
already boot native Linux on this exact device.
"""
import argparse
import gzip
from pathlib import Path
import struct
import zlib
from common import Error,require,save_json,sha
from formats import arm64_image,read_cpio,validate_dtb,align,MAX_KERNEL,MAX_SECTION,MAX_BOOT_IMAGE,_legacy_id

def extract(data,out):
    require(48<=len(data)<=MAX_BOOT_IMAGE and data[:8]==b'ANDROID!','Not a bounded Android boot image')
    ksize,_,rsize,_,ssize,_,_,page,version=struct.unpack_from('<9I',data,8)
    require(version==0 and page in (2048,4096,8192,16384) and not ssize,
            'Native extraction supports canonical v0 images only, with no second-stage payload')
    require(len(data)>=page and not any(data[1632:page]),'Truncated header or unsupported OEM header extension')
    roff=page+align(ksize,page)
    image_end=roff+align(rsize,page)
    require(64<=ksize<=MAX_KERNEL and 0<rsize<=MAX_SECTION and image_end<=len(data),
            'Invalid/truncated native boot layout')
    require(not any(data[page+ksize:roff]) and not any(data[roff+rsize:image_end]),
            'Unexpected data in native boot section padding')
    require(not any(data[image_end:]),
            'Native boot has an undeclared trailer/signature; refusing to drop it')
    kernel=data[page:page+ksize];decoder=zlib.decompressobj(31)
    require(kernel.startswith(b'\x1f\x8b'),'Expected native Image.gz with one appended pipa DTB; use explicit raw inputs for other layouts')
    try:
        raw=decoder.decompress(kernel,MAX_KERNEL+1)
    except zlib.error as exc:
        raise Error('Invalid native kernel gzip stream') from exc
    require(decoder.eof and len(raw)<=MAX_KERNEL,'Invalid/oversized kernel gzip stream')
    arm64_image(raw);require(b'Linux version ' in raw,'Kernel is not a recognizable native Linux Image')
    dtb=validate_dtb(decoder.unused_data)
    require(len(dtb)==len(decoder.unused_data),
            'More than one appended DTB or unknown appended kernel data; refusing to drop it')
    initrd=data[roff:roff+rsize];entries=read_cpio(initrd)
    require(any(e.name in ('init','./init') for e in entries),'Initramfs has no /init')
    require(data[576:608] in (bytes(32),_legacy_id(kernel,initrd,b'',b'',b'',0)),
            'Native image checksum is corrupt or uses an unknown OEM boot ID')
    try:
        cmdline=(data[64:576].split(b'\0',1)[0]+data[608:1632].split(b'\0',1)[0]).decode()
    except UnicodeDecodeError as exc:
        raise Error('Native command line is not UTF-8') from exc
    require(cmdline.strip() and '\n' not in cmdline and '\r' not in cmdline,
            'Native image needs a nonempty single-line command line; supply components manually')
    require(not out.exists(),'Output directory already exists');out.mkdir(parents=True)
    for name,value in [('Image.gz',gzip.compress(raw,mtime=0)),('linux.dtb',dtb),('initramfs.gz',initrd)]:
        (out/name).write_bytes(value)
    (out/'cmdline.txt').write_text(cmdline+'\n')
    save_json(out/'inputs.json',{'native_source_sha256':sha(data),'kernel_sha256':sha(raw),'dtb_sha256':sha(dtb),'initramfs_sha256':sha(initrd),'initramfs_unchanged':True})

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--boot',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    extract(a.boot.read_bytes(),a.output);print('Extracted private Linux inputs to',a.output)
