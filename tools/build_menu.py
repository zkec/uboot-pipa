#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build a private native Android/Linux menu from the owner's verified inputs.

No firmware, kernel, initramfs, UUID or image hash is supplied by this repository.
This host tool makes files only. It never writes a tablet's boot storage.
"""
import argparse
import difflib
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import struct
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
from common import Error
from formats import android_boot, repack_android, read_cpio, arm64_image, validate_dtb
from fdt import prepare_control


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(path, data):
    Path(path).write_bytes(data)


from common import run


def parse_fdt(data):
    """Read bounded FDT properties without running the verifier's CLI."""
    require(len(data) >= 40, 'Short FDT')
    h = struct.unpack_from('>10I', data)
    require(h[0] == 0xd00dfeed and 40 <= h[1] <= len(data), 'Invalid FDT header')
    total, pos, strings_start = h[1], h[2], h[3]
    end = pos + h[9]
    require(40 <= pos < end <= total and strings_start + h[8] <= total, 'Invalid FDT ranges')
    strings = data[strings_start:strings_start+h[8]]
    stack, props = [], {}
    while pos + 4 <= end:
        tag = struct.unpack_from('>I', data, pos)[0]; pos += 4
        if tag == 1:
            nul = data.find(b'\0', pos, end)
            require(nul >= pos, 'Unterminated FDT node')
            stack.append(data[pos:nul].decode())
            pos = (nul + 4) & ~3
        elif tag == 2:
            require(stack, 'Unbalanced FDT node')
            stack.pop()
        elif tag == 3:
            require(pos+8 <= end, 'Short FDT property')
            size, offset = struct.unpack_from('>II', data, pos); pos += 8
            require(offset < len(strings) and pos+size <= end, 'Invalid FDT property range')
            nul = strings.find(b'\0', offset)
            require(nul >= offset and stack, 'Invalid FDT property name')
            key = ('/'+'/'.join(stack[1:]), strings[offset:nul].decode())
            require(key not in props, 'Duplicate FDT property')
            props[key] = data[pos:pos+size]
            pos = (pos+size+3) & ~3
        elif tag == 4:
            pass
        elif tag == 9:
            require(not stack, 'Unbalanced FDT tree')
            return props
        else:
            raise RuntimeError('Unknown FDT token')
    raise RuntimeError('Missing FDT end token')


def source_components(args,work):
    from layout import integer
    image=args.android.read_bytes()
    reference=validate_reference(args.android_dtb.read_bytes())
    plan=json.loads(args.layout.read_text())
    require(plan.get('device')=='pipa' and plan.get('schema')==1,'Need an explicit pipa RAM plan')
    compressed=(args.linux/'Image.gz').read_bytes()
    kernel,extent,_=arm64_image(compressed)
    require(b'Linux version ' in kernel,'Expected a native Linux Image')
    if not compressed.startswith(b'\x1f\x8b'):compressed=gzip.compress(kernel,mtime=0)
    initrd=(args.linux/'initramfs.gz').read_bytes();entries=read_cpio(initrd)
    require(any(e.name in ('init','./init') for e in entries),'Native initramfs needs /init')
    original_dtb=validate_dtb((args.linux/'linux.dtb').read_bytes())
    cmdline=(args.linux/'cmdline.txt').read_text().strip()
    layout={k:integer(v) for k,v in plan.items() if k not in ('schema','device')}
    layout['linux_capacity']=max(len(kernel),extent)
    layout['initrd_capacity']=len(initrd)
    require(layout['linux_load']%0x200000==struct.unpack_from('<Q',kernel,8)[0]%0x200000,
            'Linux load address does not match ARM64 text_offset alignment')
    dtc=ROOT/'.build/u-boot/scripts/dtc/dtc'
    control=prepare_control(original_dtb,cmdline,work,dtc,layout,reference)
    manifest=json.loads((ROOT/'.build/u-boot/build-manifest.json').read_text())
    require(sha(args.u_boot.read_bytes())==manifest['u_boot_sha256'],'U-Boot build differs from its manifest')
    require(manifest.get('pipa_runtime_mmu_disabled') is True,'U-Boot must use the pipa bounded-arena/MMU-off integration')
    import re
    release=re.search(rb'Linux version ([^\s\0]+)',kernel)
    current={'kernel_release':release.group(1).decode() if release else 'unknown',
             'linux_dtb_sha256':sha(original_dtb),'slot_switch':False,
             'cmdline':cmdline,'plan':plan,'layout':layout,'source_dtb':original_dtb,'reference':reference}
    return compressed,initrd,control,current,image


def validate_reference(data):
    from layout import tree_ranges
    tree_ranges(data)
    total=struct.unpack_from('>I',data,4)[0]
    require(total<=0x200000-4096,'Android handoff DTB is too large')
    return data[:total]


def build(args):
    output = args.output.resolve()
    require(not output.exists(), 'Output directory must not already exist')
    output.mkdir(parents=True)
    work = output/'build'; work.mkdir()
    uboot = args.u_boot.read_bytes()
    require(64 <= len(uboot) < 0x300000 and struct.unpack_from('<Q', uboot, 8)[0] == 0 and
            struct.unpack_from('<Q', uboot, 16)[0] < 0x300000, 'Unsupported U-Boot image layout')
    compressed_kernel, old_initrd, control, current, base_image = source_components(args,work)
    initrd=old_initrd
    differences={"initramfs_unchanged":True}
    stock=android_boot(base_image)
    require(not stock.second,'Second-stage Android payloads are not qualified for this wrapper')
    boot_bytes=args.boot_capacity
    require(4096<=boot_bytes<=0x10000000 and boot_bytes%4096==0,'Invalid boot partition capacity')
    kernel = gzip.decompress(compressed_kernel)
    layout=current['layout']
    require(struct.unpack_from('<Q',uboot,16)[0]<=0x300000,'U-Boot early stack exceeds its padded payload region')
    for name, data in [('native-Image.gz',compressed_kernel),('initramfs.gz',initrd),
                       ('source-initramfs.gz',old_initrd),('control.dtb',control),
                       ('reference.dtb',current['reference']),('u-boot.bin',uboot),('android-sha256.bin',bytes.fromhex(sha(stock.kernel)))]:
        dump(work/name, data)
    its = '''/dts-v1/;
/ { description="Pipa native Android / Linux menu"; #address-cells=<2>;
 images {
  kernel { data=/incbin/("native-Image.gz"); type="kernel"; arch="arm64";
   os="linux"; compression="gzip"; load=<KERNEL_LOAD>; entry=<KERNEL_LOAD>; hash { algo="sha256"; }; };
  ramdisk { data=/incbin/("initramfs.gz"); type="ramdisk"; arch="arm64";
   os="linux"; compression="none"; load=<INITRD_LOAD>; hash { algo="sha256"; }; };
 };
 configurations { default="native"; native { kernel="kernel"; ramdisk="ramdisk"; }; };
};'''
    cells=lambda n: f'0x{n>>32:x} 0x{n&0xffffffff:x}'
    its=its.replace('KERNEL_LOAD',cells(layout['linux_load'])).replace('INITRD_LOAD',cells(layout['linux_initrd']))
    (work/'native.its').write_text(its)
    hostbuild = ROOT/'.build/u-boot'
    env = dict(os.environ, SOURCE_DATE_EPOCH='0',
               PATH=str(hostbuild/'scripts/dtc')+os.pathsep+os.environ['PATH'])
    run([hostbuild/'tools/mkimage','-f','native.its','native.itb'],cwd=work,env=env)
    fit = (work/'native.itb').read_bytes()
    require(len(fit) < 0x2000000, 'FIT exceeds verified staging capacity')
    props = parse_fdt(fit)
    require(props[('/images/kernel','data')] == compressed_kernel and props[('/images/ramdisk','data')] == initrd,
            'FIT component changed')
    payload = work/'payload.S'
    payload.write_text('\n'.join('.section '+section+',"a"\n.incbin "'+str(work/name)+'"' for section,name in (
        ('.ubootpayload','u-boot.bin'),('.dtbpayload','control.dtb'),
        ('.hashpayload','android-sha256.bin'),('.referencepayload','reference.dtb'),('.fitpayload','native.itb')))+'\n')
    menu, lib, source = ROOT/'src/wrapper', ROOT/'vendor/libfdt', ROOT/'src/wrapper'
    definitions=dict(layout)
    definitions['android_requires_initrd']=int(bool(stock.ramdisk) or ('/chosen','linux,initrd-start') in parse_fdt(current['reference']))
    (work/'layout.h').write_text('/* Generated private physical layout; GPL-2.0-or-later. */\n'+''.join(f'#define PIPA_{k.upper()} 0x{v:x}ULL\n' for k,v in definitions.items()))
    flags = ['--target=aarch64-none-elf','-O2','-ffreestanding','-fPIC','-fvisibility=hidden',
        '-fno-stack-protector','-fno-builtin','-fno-strict-aliasing','-fno-unwind-tables',
        '-fno-asynchronous-unwind-tables','-fno-vectorize','-fno-slp-vectorize',
        '-mgeneral-regs-only','-mstrict-align','-mbranch-protection=none',
        '-ffunction-sections','-fdata-sections','-I'+str(work),'-I'+str(source/'include'),'-I'+str(lib),
        f'-DSELECTOR_OFFSET={stock.extent}',f'-DORIGINAL_CODE1={stock.code1}',
        f'-DORIGINAL_ENTRY_OFFSET={stock.entry}',f'-DORIGINAL_BYTES={len(stock.kernel)}']
    sources = [menu/'menu-entry.S',menu/'menu-prepare.c',source/'string.c',payload,
               *[lib/n for n in ('fdt.c','fdt_ro.c','fdt_rw.c','fdt_wip.c','fdt_check.c')]]
    source_hashes = {str(p):sha(p.read_bytes()) for p in sources}
    objects = []
    for path in sources:
        obj=work/(path.stem+'.o'); run(['clang',*flags,'-c',path,'-o',obj]); objects.append(obj)
    elf=work/'selector.elf'
    run(['ld.lld','--gc-sections','--no-undefined','-T',menu/'menu.ld','-o',elf,*objects])
    require(all(sha(Path(p).read_bytes()) == digest for p,digest in source_hashes.items()),
            'Wrapper source changed during build')
    raw=elf.read_bytes(); shoff=struct.unpack_from('<Q',raw,40)[0]
    step,count,idx=struct.unpack_from('<HHH',raw,58)
    headers=[struct.unpack_from('<IIQQQQIIQQ',raw,shoff+i*step) for i in range(count)]
    strings=raw[headers[idx][4]:headers[idx][4]+headers[idx][5]]
    for h in headers:
        name=strings[h[0]:].split(b'\0',1)[0].decode()
        require(not h[5] or (name not in ('.got','.got.plt','.dynamic','.plt','.interp') and h[1] not in (4,9)),
                'Dynamic code or runtime relocation in wrapper')
    symbols={line.split()[2]:int(line.split()[0],16) for line in run(['llvm-nm','-n',elf]).splitlines() if len(line.split())==3}
    require(symbols['selector_entry']==0 and symbols['control_dtb'] >= symbols['uboot_blob']+0x300000,
            'Unsupported wrapper staging layout')
    run(['llvm-objcopy','-O','binary',elf,work/'selector.bin'])
    blob=(work/'selector.bin').read_bytes(); require(len(blob)==symbols['selector_end'], 'Wrapper extent mismatch')
    wrapped=bytearray(stock.kernel)+bytes(stock.extent-len(stock.kernel))+blob
    wrapped+=bytes(-len(wrapped)%0x200000)
    from layout import validate
    require(len(wrapped)<=0x6000000,'Combined payload exceeds the wrapper limit')
    checked_layout=validate(current['plan'],current['reference'],current['source_dtb'],
                            {'wrapped':len(wrapped),'linux':layout['linux_capacity'],'initrd':len(initrd)})
    require(stock.extent-4 < 1<<27, 'Wrapper outside ARM64 branch reach')
    struct.pack_into('<I',wrapped,4,0x14000000|((stock.extent-4)//4))
    struct.pack_into('<Q',wrapped,16,len(wrapped))
    require(wrapped[:4] == stock.kernel[:4] and wrapped[24:len(stock.kernel)] == stock.kernel[24:],
            'Original Android body changed')
    image=repack_android(stock,bytes(wrapped))
    require(len(image)<=boot_bytes,'Combined image exceeds the supplied boot partition capacity')
    dump(output/'selector.img',image)
    synthetic=b'SYNTHETIC_DO_NOT_BOOT' in current['reference'] or b'Linux version synthetic-' in kernel
    if synthetic:(output/'DO-NOT-BOOT.txt').write_text('Synthetic host-test fixture. Never boot or flash this image.\n')
    report = dict(synthetic=synthetic,schema=1,device='pipa',boot_mode='native-menu-experimental',uefi_loader=False,
        installation_supported=False,ram_only=True,
        image_sha256=sha(image),image_bytes=len(image),kernel_offset=stock.kernel_offset,
        boot_capacity=boot_bytes,layout=checked_layout,android_signature_valid=False,
        android_gki_signature_removed=bool(stock.signature),android_header_version=stock.version,original_android_boot_sha256=sha(stock.original),
        original_android_kernel_sha256=sha(stock.kernel),original_kernel_bytes=len(stock.kernel),
        original_image_size=stock.extent,original_code1=stock.code1,original_entry_offset=stock.entry,
        selector_offset=stock.extent,wrapped_kernel_bytes=len(wrapped),android_ramdisk_sha256=sha(stock.ramdisk),
        android_kernel_was_gzip=stock.compressed,symbols=symbols,linux_kernel_sha256=sha(kernel),
        linux_dtb_sha256=current['linux_dtb_sha256'],kernel_release=current['kernel_release'],
        initramfs_sha256=sha(initrd),fit_sha256=sha(fit),u_boot_sha256=sha(uboot),
        control_dtb_sha256=sha(control),force_linux_control=False,hardware_tested=False,
        requires_matching_android_companions=True,requires_installed_updater=False,
        android_handoff_dtb_sha256=sha(current['reference']),ram_plan_sha256=sha(args.layout.read_bytes()),
        slot_switch_enabled=current['slot_switch'],initramfs_unchanged=True,
        wrapper_qa_passed=False)
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    (output/'differences.json').write_text(json.dumps(differences,indent=2)+'\n')
    (output/'selector.img.sha256').write_text(report['image_sha256']+'  selector.img\n')
    print(json.dumps({k:report[k] for k in ('image_sha256','image_bytes','kernel_release','slot_switch_enabled','ram_only')},indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--android',type=Path,required=True,help='Exact unwrapped Android boot.img for this tablet/firmware')
    parser.add_argument('--android-dtb',type=Path,required=True,help='Live ABL handoff DTB captured from Android on that tablet')
    parser.add_argument('--layout',type=Path,required=True,help='Explicit reviewed RAM plan, with no default addresses')
    parser.add_argument('--boot-capacity',type=lambda s:int(s,0),required=True,help='Actual boot partition size in bytes')
    parser.add_argument('--linux',type=Path,required=True,help='Private Image.gz, linux.dtb, initramfs.gz and cmdline.txt')
    parser.add_argument('--u-boot',type=Path,default=ROOT/'.build/u-boot/u-boot-nodtb.bin')
    parser.add_argument('--output',type=Path,default=ROOT/'.build/menu')
    args=parser.parse_args();args.linux=args.linux.resolve()
    build(args)
