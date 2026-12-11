#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Create SYNTHETIC host-only fixtures. These are not bootable tablet images."""
import argparse
import gzip
import json
from pathlib import Path
import struct
from common import require,run
from formats import CpioEntry,write_cpio

ANDROID_DTS='''/dts-v1/;
/ { #address-cells=<2>; #size-cells=<2>;
 compatible="qcom,kona-mtp","qcom,kona","qcom,mtp"; qcom,board-id=<0x34 0>;
 memory { device_type="memory"; reg=<0 0x80000000 0 0x80000000>; };
 chosen { bootargs="androidboot.hardware=qcom androidboot.slot_suffix=_a SYNTHETIC_DO_NOT_BOOT";
  linux,initrd-start=<0 0xb6000000>; linux,initrd-end=<0 0xb6100000>; };
 reserved-memory { #address-cells=<2>; #size-cells=<2>; ranges;
  cont_splash_region@9c000000 { reg=<0 0x9c000000 0 0x2300000>; no-map; };
  trusted@86000000 { reg=<0 0x86000000 0 0x1000000>; no-map; };
 };
};
'''
LINUX_DTS=ANDROID_DTS.replace('"qcom,kona-mtp","qcom,kona","qcom,mtp"','"xiaomi,pipa","qcom,sm8250"').replace('SYNTHETIC_DO_NOT_BOOT','root=/dev/nonexistent SYNTHETIC_DO_NOT_BOOT').replace('cont_splash_region@9c000000','cont-splash@9c000000')
PLAN={'schema':1,'device':'pipa','android_load':'0xa0000000','control_dtb':'0xb4000000',
      'linux_dtb':'0xb4200000','linux_load':'0xa8000000','linux_initrd':'0xac000000',
      'uboot_arena_start':'0xc0000000','uboot_arena_size':'0x8000000'}

def kernel(flavour):
    raw=bytearray(0x100000)
    flags = 8 if flavour == 'linux' else 0
    struct.pack_into('<IIQQQ',raw,0,0x14000020,0xd503201f,0,0x200000,flags)
    raw[56:60]=b'ARM\x64'
    raw[128:132]=struct.pack('<I',0xd503201f)
    version = b'Linux version synthetic-pipa-' + flavour.encode() + b'\0'
    raw[256:256+len(version)] = version
    return bytes(raw)

def create(out):
    require(not out.exists(),'Choose a new fixture directory')
    out.mkdir(parents=True);(out/'linux').mkdir()
    for name,text in [('android-handoff',ANDROID_DTS),('linux/linux',LINUX_DTS)]:
        (out/(name+'.dts')).write_text(text)
        run(['dtc','-I','dts','-O','dtb','-o',out/(name+'.dtb'),out/(name+'.dts')])
    raw=kernel('android')
    header=bytearray(4096);header[:8]=b'ANDROID!'
    # Header-v3 with a genuine embedded ramdisk exercises the pipa format path.
    ramdisk=b'SYNTHETIC ANDROID INITRD NEVER BOOT'.ljust(4096,b'\0')
    struct.pack_into('<IIII',header,8,len(raw),len(ramdisk),0,1580)
    struct.pack_into('<I',header,40,3)
    (out/'android.img').write_bytes(header+raw+ramdisk)
    fields=[0]*13;fields[1]=0o100755;fields[4]=1
    init=write_cpio([CpioEntry('init',fields,b'#!/bin/sh\necho SYNTHETIC_DO_NOT_BOOT\nexit 1\n'),CpioEntry('TRAILER!!!',[0]*13,b'')])
    (out/'linux/Image.gz').write_bytes(gzip.compress(kernel('linux'),mtime=0))
    (out/'linux/initramfs.gz').write_bytes(init)
    (out/'linux/cmdline.txt').write_text('root=/dev/nonexistent SYNTHETIC_DO_NOT_BOOT\n')
    (out/'layout.json').write_text(json.dumps(PLAN,indent=2)+'\n')
    (out/'DO-NOT-BOOT.txt').write_text('Synthetic host-only test data. Never send any resulting image to fastboot.\n')
    print('Created synthetic HOST-ONLY fixtures in',out)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    create(p.parse_args().output)
