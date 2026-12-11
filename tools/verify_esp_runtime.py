# SPDX-License-Identifier: GPL-3.0-only
"""Run the linked EFI memory policy and menu command against synthetic UFS devices."""
import re
import struct
import subprocess
from contextlib import contextmanager

from unicorn import UC_HOOK_CODE
from unicorn import arm64_const as reg

from layout import DT_BYTES, initrd_range, overlaps, tree_ranges

EFI_ERROR = 1 << 63


def dwarf(obj, name, enumerators=False):
    output = subprocess.check_output(['llvm-dwarfdump', '--name=' + name, '--show-children',
                                      '--recurse-depth=1', obj], text=True)
    attr = 'const_value' if enumerators else 'data_member_location'
    values = {}
    for block in re.split('DW_TAG_(?:enumerator|member)\\n', output)[1:]:
        key = re.search(r'DW_AT_name\s+\("([^"]+)"\)', block)
        val = re.search(r'DW_AT_' + attr + r'\s+\((0x[0-9a-f]+|\d+)\)', block)
        if key and val:
            values[key[1]] = int(val[1], 0)
    return values


@contextmanager
def calls(arm, relocated, implementations):
    handles = []
    try:
        for name, impl in implementations.items():
            addr = arm.address(name, relocated)
            def invoke(uc, pc, size, impl):
                args = [uc.reg_read(reg.UC_ARM64_REG_X0 + i) for i in range(6)]
                answer = impl(args)
                uc.reg_write(reg.UC_ARM64_REG_X0, answer or 0)
                uc.reg_write(reg.UC_ARM64_REG_PC, uc.reg_read(reg.UC_ARM64_REG_LR))
            handles.append(arm.u.hook_add(UC_HOOK_CODE, invoke, impl, begin=addr, end=addr))
        yield
    finally:
        for h in handles:
            arm.u.hook_del(h)


def check_memory(arm, relocated):
    p, d = arm.package, arm.package.d
    # All list handling, FDT parsing, exclusion sorting and gap generation run
    # as linked. Capture the resulting conventional-memory ranges at lmb_add.
    memory = []
    arena = d['uboot_arena_start']
    arm.map(arena + 0x800000, 0x200000)
    arm.call('mem_malloc_init', arena + 0x800000, 0x200000, code_base=relocated)
    with calls(arm, relocated, {'lmb_add': lambda a: memory.append(tuple(a[:2]))}):
        arm.call('lmb_arch_add_memory', code_base=relocated)
    _, banks, reserved, _ = tree_ranges(p.tree)
    _, _, native_reserved, _ = tree_ranges(p.control, native=True)
    holes = [*reserved, *native_reserved, (p.base, len(p.image)), (p.dt, len(p.tree)),
             (d['control_dtb'], DT_BYTES), (d['linux_dtb'], DT_BYTES),
             (0x9c000000, 0x2300000), (0x80860000, 0x20000), (0x80900000, 0x200000)]
    if initrd := initrd_range(p.props):
        holes.append(initrd)
    expected = []
    for base, size in banks:
        start, end = (base+4095) & ~4095, (base+size) & ~4095
        for lo, hi in sorted((a & ~4095, (a+n+4095) & ~4095) for a, n in holes):
            if hi <= start or lo >= end:
                continue
            if lo > start:
                expected.append((start, lo-start))
            start = max(start, hi)
        if end > start:
            expected.append((start, end-start))
    assert sorted(memory) == sorted(expected) and memory, ('EFI conventional RAM', memory, expected)
    assert all(not overlaps(m, h) for m in memory for h in holes)


def check_esp_runtime(arm, prepared):
    p, d = arm.package, arm.package.d
    arena = d['uboot_arena_start']
    relocated, gd, stack = arena + 0x200000, arena + 0x110000, arena + 0x1f0000
    arm.map(stack-0x20000, 0x20000)
    arm.map(relocated, max(p.symbols['__bss_end'], len(p.uboot)))
    arm.u.reg_write(reg.UC_ARM64_REG_SP, stack)
    arm.call('relocate_code', relocated)
    arm.u.mem_write(gd + p.gd_fdt, struct.pack('<Q', prepared))
    arm.u.mem_write(gd + p.gd_flags, struct.pack('<Q', 0x201))  # relocated, full malloc
    arm.u.reg_write(reg.UC_ARM64_REG_X18, gd)
    check_memory(arm, relocated)
    from verify_esp_mmu import check_mmu
    check_mmu(arm, relocated, prepared)
    # Early EFI commands must leave a later explicit, qualified attempt possible.
    assert arm.call('efi_init_obj_list', code_base=relocated) == EFI_ERROR | 6

    obj = p.build / 'cmd/pipa_esp.o'
    dev, uc, desc, part, info = [dwarf(obj, typ) for typ in
                                 ('udevice', 'uclass', 'blk_desc', 'disk_part', 'disk_partition')]
    ids = dwarf(obj, 'uclass_id', enumerators=True)
    area = arena + 0xb00000
    arm.map(area, 0x10000)
    addr = lambda i: area + 0x200*i
    klass, host, ctrl, disk, pd1, pd2, diskdata, part1, part2 = [addr(i) for i in range(1, 10)]
    def put(at, fmt, *values):
        arm.u.mem_write(at, struct.pack('<' + fmt, *values))
    def chain(head, nodes):
        points = [head] + nodes
        for i, point in enumerate(points):
            put(point, 'QQ', points[(i+1) % len(points)], points[i-1])
    chain(klass + uc['dev_head'], [ctrl + dev['uclass_node']])
    put(ctrl + dev['parent'], 'Q', host)
    put(disk + dev['uclass_plat_'], 'Q', diskdata)
    for i, (pd, partdata) in enumerate(((pd1, part1), (pd2, part2))):
        put(pd + dev['uclass_plat_'], 'Q', partdata)
        put(partdata + part['partnum'], 'I', i + 3)
        put(partdata + part['gpt_part_info'] + info['bootable'], 'I', 2)
    put(diskdata + desc['uclass_id'], 'I', ids['UCLASS_SCSI'])
    put(diskdata + desc['devnum'], 'I', 9)
    dtype = {host: 'UCLASS_UFS', ctrl: 'UCLASS_SCSI', disk: 'UCLASS_BLK',
             pd1: 'UCLASS_PARTITION', pd2: 'UCLASS_PARTITION'}
    store = arm.address('efi_system_partition', relocated)
    arm.map(d['linux_dtb'], DT_BYTES)
    for case in ('absent', 'non-ufs', 'not-gpt', 'ordinary-partition', 'multiple',
                 'not-fat', 'registered', 'fallback', 'missing-loader', 'efi-returned-error'):
        events = []
        dtype[host] = 'UCLASS_USB' if case == 'non-ufs' else 'UCLASS_UFS'
        put(store, 'iIB', -1, 0, 0)
        put(diskdata + desc['part_type'], 'B', 0 if case == 'not-gpt' else 5)
        put(part1 + part['gpt_part_info'] + info['bootable'], 'I', 0 if case == 'ordinary-partition' else 2)
        chain(ctrl + dev['child_head'], [])
        partitions = [] if case == 'absent' else [pd1, pd2] if case == 'multiple' else [pd1]
        chain(disk + dev['child_head'], [a + dev['sibling_node'] for a in partitions])
        def uclass_get(a):
            assert a[0] == ids['UCLASS_SCSI']
            put(a[1], 'Q', klass)
        def enumerate_luns(a):
            assert a[0] == ctrl
            chain(ctrl + dev['child_head'], [disk + dev['sibling_node']])
        def fat(a):
            assert a[:2] == [diskdata, 3]
            return -1 if case == 'not-fat' else 0
        def initialize(a):
            assert struct.unpack('<IIB', arm.read(store, 9)) == (ids['UCLASS_SCSI'], 9, 3)
            events.append('efi')
        def bootmgr(a):
            events.append('bootmgr')
            if case != 'registered':
                return EFI_ERROR | 14
            put(a[0], 'Q', addr(20))
            put(a[1], 'Q', addr(21))
        def part_path(a):
            assert a[:2] == [diskdata, 3]
            return addr(22)
        def file_path(a):
            assert a[0] == addr(22) and arm.read(a[1], 22).split(b'\0')[0] == b'/EFI/BOOT/BOOTAA64.EFI'
            return addr(23)
        def load(a):
            assert a[0] == 1 and a[2:5] == [addr(23), 0, 0]
            events.append('fallback')
            put(a[5], 'Q', addr(20))
            return EFI_ERROR | 14 if case == 'missing-loader' else 0
        def install_dt(a):
            assert a[0] == d['linux_dtb']
            props = arm.prop_tree(a[0])
            assert ('/', 'compatible') in props
            assert not any(n == '/chosen' and (k.startswith('pipa,') or k in
                           ('bootargs', 'linux,initrd-start', 'linux,initrd-end')) for n, k in props)
            assert not any(n == '/chosen/framebuffer' for n, k in props)
            events.append('dt')
        def execute(a):
            assert a[:2] == [addr(20), addr(21) if case == 'registered' else 0]
            events.append('exec')
            return EFI_ERROR | 1 if case == 'efi-returned-error' else 0
        impl = {'uclass_get': uclass_get, 'scsi_scan_dev': enumerate_luns,
                'device_get_uclass_id': lambda a: ids[dtype[a[0]]], 'device_probe': lambda a: 0,
                'fat_register_device': fat, 'efi_init_obj_list': initialize, 'efi_bootmgr_load': bootmgr,
                'efi_dp_from_part': part_path, 'efi_dp_from_file': file_path,
                'efi_free_pool': lambda a: 0, '__efi_entry_check': lambda a: 1,
                '__efi_exit_check': lambda a: 1, 'efi_load_image': load, 'efi_install_fdt': install_dt,
                'do_bootefi_exec': execute, 'printf': lambda a: 0}
        with calls(arm, relocated, impl):
            status = arm.call('do_pipa_esp', 0, 0, 1, 0, code_base=relocated)
        if case == 'registered':
            assert status == 0 and events == ['efi', 'bootmgr', 'dt', 'exec']
        elif case in ('fallback', 'efi-returned-error'):
            assert (status == 0) == (case == 'fallback')
            assert events == ['efi', 'bootmgr', 'fallback', 'dt', 'exec']
        elif case == 'missing-loader':
            assert status and events == ['efi', 'bootmgr', 'fallback']
        else:
            assert status and not events and struct.unpack('<i', arm.read(store, 4))[0] == -1
    # Exercise the same linked cache/MMU teardown used by Android OS_GO after
    # the menu ran with EFI's required cacheable identity mappings.
    arm.call('cleanup_before_linux', code_base=relocated)
    sctlr = arm.u.reg_read(reg.UC_ARM64_REG_CP_REG, (1, 0, 3, 0, 0))
    assert not sctlr & 5, ('Linux boot-protocol MMU/D-cache state', hex(sctlr))
