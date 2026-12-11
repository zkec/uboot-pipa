#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Create SYNTHETIC host-only fixtures. These are not bootable tablet images."""
import argparse
import json
from pathlib import Path
import struct
from common import require,run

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

# Only for host validation. The references match the upstream SM8250 binding.
LINUX_DTS += '''
/ {
 soc@0 { compatible="simple-bus"; #address-cells=<2>; #size-cells=<2>; ranges;
  gcc: clock-controller@100000 { compatible="qcom,gcc-sm8250"; reg=<0 0x100000 0 0x1f0000>;
   #clock-cells=<1>; #reset-cells=<1>; #power-domain-cells=<1>; };
  rpmh: ref-clock { compatible="qcom,sm8250-rpmh-clk"; #clock-cells=<1>; };
  smmu: iommu@15000000 { compatible="qcom,sm8250-smmu-500","qcom,smmu-500";
   reg=<0 0x15000000 0 0x100000>; #iommu-cells=<2>; };
  host: ufshc@1d84000 { compatible="qcom,sm8250-ufshc","qcom,ufshc","jedec,ufs-2.0";
   reg=<0 0x1d84000 0 0x3000>; phys=<&phy>; phy-names="ufsphy";
   resets=<&gcc 33>; reset-names="rst"; #reset-cells=<1>; power-domains=<&gcc 4>;
   iommus=<&smmu 0xe0 0>,<&smmu 0x4e0 0>;
   clock-names="core_clk","bus_aggr_clk","iface_clk","core_clk_unipro","ref_clk",
               "tx_lane0_sync_clk","rx_lane0_sync_clk","rx_lane1_sync_clk";
   clocks=<&gcc 162>,<&gcc 6>,<&gcc 161>,<&gcc 171>,<&rpmh 0>,<&gcc 170>,<&gcc 168>,<&gcc 169>;
  };
  phy: phy@1d87000 { compatible="qcom,sm8250-qmp-ufs-phy"; reg=<0 0x1d87000 0 0x1000>;
   #phy-cells=<0>; clocks=<&rpmh 0>,<&gcc 166>,<&gcc 148>; clock-names="ref","ref_aux","qref";
   resets=<&host 0>; reset-names="ufsphy"; power-domains=<&gcc 4>; };
 };
};
'''
PLAN={'schema':2,'device':'pipa','android_load':'0xa0000000','control_dtb':'0xb4000000',
      'linux_dtb':'0xb4200000',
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
    (out/'layout.json').write_text(json.dumps(PLAN,indent=2)+'\n')
    (out/'DO-NOT-BOOT.txt').write_text('Synthetic host-only test data. Never send any resulting image to fastboot.\n')
    print('Created synthetic HOST-ONLY fixtures in',out)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    create(p.parse_args().output)
