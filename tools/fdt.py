# SPDX-License-Identifier: GPL-3.0-only
"""Bounded FDT reader and control-tree preparation; no device I/O."""
import struct
from common import require,run

def properties(data):
    require(len(data)>=40,'Short device tree')
    h=struct.unpack_from('>10I',data)
    require(h[0]==0xd00dfeed and 40<=h[1]<=len(data),'Invalid FDT size/magic')
    total,pos,strings_start=h[1],h[2],h[3];end=pos+h[9]
    require(40<=pos<end<=total and strings_start+h[8]<=total,'Invalid FDT ranges')
    strings=data[strings_start:strings_start+h[8]];stack=[];out={}
    while pos+4<=end:
        tag=struct.unpack_from('>I',data,pos)[0];pos+=4
        if tag==1:
            nul=data.find(b'\0',pos,end);require(nul>=pos,'Unterminated node')
            stack.append(data[pos:nul].decode());pos=(nul+4)&~3
        elif tag==2:
            require(stack,'Unbalanced node');stack.pop()
        elif tag==3:
            require(pos+8<=end,'Short property');n,off=struct.unpack_from('>II',data,pos);pos+=8
            require(off<len(strings) and pos+n<=end,'Invalid property bounds')
            nul=strings.find(b'\0',off);require(nul>=off and stack,'Invalid property name')
            key=('/'+'/'.join(stack[1:]),strings[off:nul].decode())
            require(key not in out,'Duplicate property');out[key]=data[pos:pos+n];pos=(pos+n+3)&~3
        elif tag==4:pass
        elif tag==9:
            require(not stack,'Unbalanced tree');return out
        else:require(False,'Unknown FDT token')
    require(False,'FDT terminator missing')

def prepare_control(source, cmdline, work, dtc, layout, android_dtb):
    from layout import tree_ranges, FB
    props,banks,reservations,memory=tree_ranges(source,native=True)
    ap,abanks,ares,amemory=tree_ranges(android_dtb)
    require(b'xiaomi,pipa' in props.get(('/','compatible'),b'').split(b'\0'),'DTB must identify xiaomi,pipa')
    require(0<len(cmdline.encode())<4096 and '\0' not in cmdline and '\n' not in cmdline,'Invalid Linux command line')
    source_file=work/'linux-source.dtb';source_file.write_bytes(source)
    run([dtc,'-I','dtb','-O','dts','-o',work/'linux-source.dts',source_file])
    original=(work/'linux-source.dts').read_text()
    # Normalize names used by the generic Qualcomm board and the boot command.
    nodes={p for p,k in props}
    extra='/ {\n'
    for path in sorted(nodes):
        if path.startswith('/chosen/') and (props.get((path,'compatible'))==b'simple-framebuffer\0'):
            extra+='};\n&{'+path+'} { status="disabled"; };\n/ {\n'
    if memory!='/memory':extra+='/delete-node/ '+memory[1:]+';\n'
    cells=lambda vals:' '.join(f'0x{half:x}' for x in vals for half in (x>>32,x&0xffffffff))
    escaped=cmdline.replace('\\','\\\\').replace('"','\\"')
    extra+='memory { device_type="memory"; reg=<'+cells([v for pair in abanks for v in pair])+'>; };\n'
    extra+='chosen { #address-cells=<2>; #size-cells=<2>; ranges;\n'
    extra+='pipa,native-boot="experimental-v1"; pipa,linux-bootargs="'+escaped+'";\n'
    extra+='pipa,uboot-arena=<'+cells([layout['uboot_arena_start'],layout['uboot_arena_size']])+'>;\n'
    extra+='pipa,os-fdt=<'+cells([layout['linux_dtb']])+'>;\n'
    extra+='pipa,bootm-low="'+format(layout['linux_load'],'x')+'"; pipa,bootm-size="'+format(layout['linux_capacity'],'x')+'";\n'
    extra+='framebuffer { compatible="simple-framebuffer"; reg=<'+cells(FB)+'>; width=<1800>; height=<2880>; stride=<7200>; format="a8r8g8b8"; status="okay"; };\n};\n'
    # Preserve all native reservations and add stock firmware ranges as no-map.
    # A duplicate exclusion is harmless; dropping a secure reservation is not.
    extra+='reserved-memory { #address-cells=<2>; #size-cells=<2>; ranges;\n'
    for i,region in enumerate(ares):
        if region in reservations:continue
        extra+='pipa-firmware-'+str(i)+' { reg=<'+cells(region)+'>; no-map; };\n'
    extra+='};\n};\n'
    (work/'control.dts').write_text(original+extra)
    run([dtc,'-I','dts','-O','dtb','-o',work/'control.dtb',work/'control.dts'])
    return (work/'control.dtb').read_bytes()
