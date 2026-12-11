#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Emulate the real wrapper, stopping at U-Boot/Android entry, not running an OS."""
import sys
if not __debug__:
    raise SystemExit("Refusing optimized Python: wrapper checks must stay enabled")
import argparse
import gc
import gzip
import hashlib
import json
from pathlib import Path
import struct
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM,UC_HOOK_CODE,UC_HOOK_MEM_WRITE
import unicorn.arm64_const as reg
from fdt import properties
from layout import initrd_range,DT_BYTES


def sha(data):return hashlib.sha256(data).hexdigest()

def set_property(tree,path,name,value):
    data=bytearray(tree);h=struct.unpack_from('>10I',data);pos=h[2];names=data[h[3]:h[3]+h[8]];stack=[]
    while pos<h[2]+h[9]:
        token=struct.unpack_from('>I',data,pos)[0];pos+=4
        if token==1:
            end=data.index(0,pos);stack.append(data[pos:end].decode());pos=(end+4)&~3
        elif token==2:stack.pop()
        elif token==3:
            n,off=struct.unpack_from('>II',data,pos);pos+=8
            key=names[off:].split(b'\0',1)[0].decode()
            if '/'+('/'.join(stack[1:]))==path and key==name:
                assert len(value)==n,(name,n,len(value));data[pos:pos+n]=value;return bytes(data)
            pos=(pos+n+3)&~3
        elif token==4:pass
        elif token==9:break
    raise AssertionError((path,name,'not found'))

def check(out):
    r=json.loads((out/'report.json').read_text());image=(out/'selector.img').read_bytes()
    assert r['device']=='pipa' and r['ram_only'] and not r['installation_supported']
    assert sha(image)==r['image_sha256']
    kernel=image[r['kernel_offset']:r['kernel_offset']+r['wrapped_kernel_bytes']]
    tree=(out/'build/reference.dtb').read_bytes();old_props=properties(tree)
    control=(out/'build/control.dtb').read_bytes();control_props=properties(control)
    symbols=r['symbols'];offset=r['selector_offset'];layout=r['layout'];base=layout['android_load']
    expected_dtb=layout['control_dtb'];uboot=kernel[offset+symbols['uboot_blob']:offset+symbols['uboot_end']]
    fit=kernel[offset+symbols['fit_blob']:offset+symbols['fit_end']]
    fit_props=properties(fit)
    assert sha(fit)==r['fit_sha256'] and sha(uboot)==r['u_boot_sha256']
    assert sha(fit_props[('/images/ramdisk','data')])==r['initramfs_sha256']
    assert sha(gzip.decompress(fit_props[('/images/kernel','data')]))==r['linux_kernel_sha256']
    original_initrd=initrd_range(old_props)
    memory=next(p for (p,k),v in old_props.items() if k=='device_type' and v==b'memory\0')
    reserved=next(p for (p,k),v in old_props.items() if p.startswith('/reserved-memory/') and k=='reg' and len(v)==16)
    # Choose an unmapped-by-plan address for the original DT fixture.
    used=[(base,len(kernel)),(layout['control_dtb'],DT_BYTES),(layout['linux_dtb'],DT_BYTES),
          (layout['linux_load'],layout['linux_capacity']),(layout['linux_initrd'],layout['initrd_capacity']),
          (layout['uboot_arena_start'],layout['uboot_arena_size'])]
    if original_initrd:used.append(original_initrd)
    from layout import overlaps
    dt=next(x for x in range(0x90000000,0xf0000000,DT_BYTES) if all(not overlaps((x,DT_BYTES),a) for a in used))
    cases=[('normal',None),('el1t',None),('el2h',None),('el2t',None),
           ('wrong-load',None),('bad-magic',None),('oversized-fdt',None),('unaligned-fdt',None),
           ('foreign-board',None),('foreign-compatible',None),('changed-memory',None),
           ('new-reservation',None),('missing-bootargs',None),('fdt-in-source',None),
           ('fdt-in-output',None),('fdt-in-arena',None),('fdt-in-stack',None),('fdt-in-framebuffer',None)]
    if original_initrd:cases += [('initrd-in-output',None),('initrd-in-framebuffer',None),('missing-initrd',None)]
    results=[]
    for name,_ in cases:
        actual_base=base+0x200000 if name=='wrong-load' else base
        tree_addr=dt;original_tree=bytes(tree)
        if name=='bad-magic':original_tree=b'BAD!'+tree[4:]
        elif name=='oversized-fdt':original_tree=tree[:4]+struct.pack('>I',DT_BYTES+4)+tree[8:]
        elif name=='foreign-board':original_tree=set_property(tree,'/','qcom,board-id',struct.pack('>II',0x35,0))
        elif name=='foreign-compatible':
            v=old_props[('/','compatible')];original_tree=set_property(tree,'/','compatible',b'X'+v[1:])
        elif name=='changed-memory':
            v=bytearray(old_props[(memory,'reg')]);v[-1]^=1;original_tree=set_property(tree,memory,'reg',v)
        elif name=='new-reservation':original_tree=set_property(tree,reserved,'reg',struct.pack('>QQ',layout['control_dtb'],DT_BYTES))
        elif name=='missing-bootargs':original_tree=tree.replace(b'bootargs\0',b'bootargx\0')
        elif name=='fdt-in-source':tree_addr=actual_base+offset+symbols['dt_scratch']
        elif name=='fdt-in-output':tree_addr=expected_dtb
        elif name=='fdt-in-arena':tree_addr=layout['uboot_arena_start']
        elif name=='fdt-in-stack':tree_addr=(actual_base+offset+symbols['stack_end']-256)&~7
        elif name=='fdt-in-framebuffer':tree_addr=0x9c000000
        elif name in ('initrd-in-output','initrd-in-framebuffer'):
            start=expected_dtb if name=='initrd-in-output' else 0x9c000000
            original_tree=set_property(tree,'/chosen','linux,initrd-start',struct.pack('>Q',start))
            original_tree=set_property(original_tree,'/chosen','linux,initrd-end',struct.pack('>Q',start+0x10000))
        elif name=='missing-initrd':original_tree=tree.replace(b'linux,initrd-start\0',b'linux,initrd-starx\0')
        u=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
        # Map only pages used by this case, including source/scratch and sentinels.
        mapped=set()
        def map_region(addr,size):
            pages=[p for p in range(addr&~4095,(addr+size+4095)&~4095,4096) if p not in mapped]
            if not pages:return
            start=previous=pages[0]
            for page in pages[1:]:
                if page!=previous+4096:
                    u.mem_map(start,previous+4096-start);start=page
                previous=page
            u.mem_map(start,previous+4096-start)
            mapped.update(pages)
        map_region(actual_base,len(kernel));map_region(tree_addr,DT_BYTES);map_region(expected_dtb,DT_BYTES)
        u.mem_write(actual_base,kernel);u.mem_write(tree_addr,original_tree)
        sentinel=b'ANDROID INITRD MUST REMAIN UNCHANGED'
        if original_initrd:
            map_region(original_initrd[0],4096);u.mem_write(original_initrd[0],sentinel)
        initial_sp=0x7f008000
        u.reg_write(reg.UC_ARM64_REG_PSTATE,{'el1t':0x3c4,'el2h':0x3c9,'el2t':0x3c8}.get(name,0x3c5))
        u.reg_write(reg.UC_ARM64_REG_SP,initial_sp)
        initial=[tree_addr+(name=='unaligned-fdt'),0x11223344,0x55667788,0x99aabbcc]
        for i,v in enumerate(initial):u.reg_write(getattr(reg,'UC_ARM64_REG_X'+str(i)),v)
        state={'target':None,'kernel_writes':[],'output_writes':0}
        def stop(uc,address,size,target):state['target']=target;uc.emu_stop()
        android_entry=actual_base+r['original_entry_offset'];uboot_entry=actual_base+offset+symbols['uboot_blob']
        u.hook_add(UC_HOOK_CODE,stop,'android',begin=android_entry,end=android_entry)
        u.hook_add(UC_HOOK_CODE,stop,'uboot',begin=uboot_entry,end=uboot_entry)
        def kernel_write(uc,access,address,size,value,user):state['kernel_writes'].append((address,size))
        def output_write(uc,access,address,size,value,user):state['output_writes']+=1
        u.hook_add(UC_HOOK_MEM_WRITE,kernel_write,begin=actual_base,end=actual_base+r['original_kernel_bytes']-1)
        u.hook_add(UC_HOOK_MEM_WRITE,output_write,begin=expected_dtb,end=expected_dtb+DT_BYTES-1)
        u.emu_start(actual_base,0,timeout=10_000_000,count=500_000_000)
        valid=name in ('normal','el1t','el2h','el2t')
        assert state['target']==('uboot' if valid else 'android'),(name,state,hex(u.reg_read(reg.UC_ARM64_REG_PC)))
        assert state['kernel_writes']==[(actual_base+4,4),(actual_base+16,8)],(name,state)
        assert sha(u.mem_read(actual_base,r['original_kernel_bytes']))==r['original_android_kernel_sha256']
        assert bytes(u.mem_read(tree_addr,len(original_tree)))==original_tree
        if original_initrd:assert bytes(u.mem_read(original_initrd[0],len(sentinel)))==sentinel
        actual=[u.reg_read(getattr(reg,'UC_ARM64_REG_X'+str(i))) for i in range(4)]
        if valid:
            assert actual==[expected_dtb,0,0,0],(name,actual)
            assert bytes(u.mem_read(uboot_entry,len(uboot)))==uboot
            fit_addr=actual_base+offset+symbols['fit_blob']
            assert sha(u.mem_read(fit_addr,len(fit)))==r['fit_sha256']
            header=bytes(u.mem_read(expected_dtb,40));size=struct.unpack_from('>I',header,4)[0]
            props=properties(bytes(u.mem_read(expected_dtb,size)))
            assert props[('/memory','reg')]==old_props[(memory,'reg')]
            assert props[('/chosen','bootargs')]==old_props[('/chosen','bootargs')]
            for key,value in [('pipa,android-image',actual_base),('pipa,android-fdt',tree_addr),('linux,initrd-start',fit_addr),('linux,initrd-end',fit_addr+len(fit))]:
                assert props[('/chosen',key)]==struct.pack('>Q',value)
            assert props[('/chosen','pipa,android-sha256')]==bytes.fromhex(r['original_android_kernel_sha256'])
            assert props[('/chosen','pipa,linux-bootargs')]==control_props[('/chosen','pipa,linux-bootargs')]
        else:
            assert actual==initial and u.reg_read(reg.UC_ARM64_REG_SP)==initial_sp,(name,actual,initial)
            assert not state['output_writes'],(name,'failure path wrote output DTB')
        results.append({'case':name,'target':state['target'],'android_kernel_fdt_initrd_unchanged':True})
        print('PASS',name,'->',state['target'],flush=True)
        del u;gc.collect()
    (out/'qa.json').write_text(json.dumps({'image_sha256':r['image_sha256'],'cases':results,'hardware_tested':False},indent=2)+'\n')
    r['wrapper_qa_passed']=True
    (out/'report.json').write_text(json.dumps(r,indent=2)+'\n')
    print('PASS',len(results),'actual ARM64 wrapper cases. No U-Boot/OS/hardware execution.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--directory',type=Path,required=True)
    check(p.parse_args().directory.resolve())
