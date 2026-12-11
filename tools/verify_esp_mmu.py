# SPDX-License-Identifier: GPL-3.0-only
"""Check pipa's linked AArch64 identity map and the actual hardware table descriptors."""
import struct

from unicorn import arm64_const as reg

from layout import tree_ranges
from verify_esp_runtime import dwarf

PAGE = 4096
XN = (1 << 53) | (1 << 54)
DEVICE = XN
NORMAL = (4 << 2) | (3 << 8)
SHARED = (3 << 2) | (3 << 8) | XN
PA_MASK = ((1 << 48) - 1) & -PAGE
ATTR_MASK = (7 << 2) | (3 << 8) | XN


def check_mmu(arm, relocated, prepared):
    p = arm.package
    readq = lambda addr: struct.unpack('<Q', arm.read(addr, 8))[0]
    # A syntactically valid ABL DT located inside the (unadvertised or
    # explicitly shared) Qualcomm SMEM aperture must never be read with the MMU on.
    arm.load(0x80900000, p.tree)
    rejected = arm.call('pipa_esp_build_mmu_map', prepared, 0x80900000, code_base=relocated)
    assert rejected & (1 << 31), 'accepted an original FDT in firmware-owned memory'
    regions = arm.call('pipa_esp_build_mmu_map', prepared, p.dt, code_base=relocated)
    assert 0 < regions < 512, ('EFI identity map rejected', hex(regions))
    array = readq(arm.address('mem_map', relocated))
    mappings = []
    for i in range(regions):
        va, pa, size, attr = struct.unpack('<4Q', arm.read(array + i * 32, 32))
        assert va == pa and not (va | size) & (PAGE - 1) and size
        assert attr in (DEVICE, NORMAL, SHARED)
        mappings.append((pa, pa + size, attr))
    assert arm.read(array + regions * 32, 32) == bytes(32)
    mappings.sort()
    assert all(a[1] <= b[0] for a, b in zip(mappings, mappings[1:]))

    props, _, native_reserved, _ = tree_ranges(p.control, native=True)
    _, banks, reserved, _ = tree_ranges(p.tree)
    compat = {name for (path, key), names in props.items() if key == 'compatible'
              for name in names.split(b'\0')}
    windows = [(0x9c000000, 0x9e300000, True),
               (0x80860000, 0x80880000, b'qcom,cmd-db' in compat),
               (0x80900000, 0x80b00000, b'qcom,smem' in compat)]
    expected = [(PAGE, 1 << 31, DEVICE)] + [(a, b, SHARED) for a, b, use in windows if use]
    holes = [(a & -PAGE, (a+n+PAGE-1) & -PAGE) for a, n in reserved + native_reserved]
    holes.extend((a, b) for a, b, _ in windows)
    for a, n in banks:
        lo = (a + PAGE - 1) & -PAGE
        end = (a + n) & -PAGE
        for start, stop in sorted(holes):
            if lo >= end or start >= end:
                break
            if stop <= lo:
                continue
            if lo < start:
                expected.append((lo, start, NORMAL))
            lo = stop
        if lo < end:
            expected.append((lo, end, NORMAL))
    assert mappings == sorted(expected), ('MMU mappings', mappings, expected)

    # Populate the real upstream translation tables, then walk the same physical
    # descriptors the CPU would see. Check both sides of every attribute boundary.
    table = p.d['uboot_arena_start'] + 0x4000000
    table_size = 8 * 1024 * 1024
    arm.map(table, table_size)
    obj = p.build / 'cmd/pipa_esp_mmu.o'
    gd = arm.u.reg_read(reg.UC_ARM64_REG_X18)
    arch = gd + dwarf(obj, 'global_data')['arch']
    offsets = dwarf(obj, 'arch_global_data')
    addr = {key: arch + offsets[key] for key in ('tlb_addr', 'tlb_size', 'tlb_fillptr', 'tlb_emerg')}
    for key, value in [('tlb_addr', table), ('tlb_size', table_size), ('tlb_fillptr', 0), ('tlb_emerg', 0)]:
        arm.u.mem_write(addr[key], struct.pack('<Q', value))
    def sysreg(crn, crm=0, op2=0):
        return arm.u.reg_read(reg.UC_ARM64_REG_CP_REG, (crn, crm, 3, 0, op2))
    assert not sysreg(1) & 5  # SCTLR_EL1.M and C at ABL entry.
    arm.call('enable_caches', code_base=relocated)
    assert sysreg(1) & 0x1005 == 0x1005  # MMU, data caching and instruction caching.
    assert sysreg(2) & PA_MASK == table  # TTBR0_EL1
    assert sysreg(10, 2) & ((1 << 40) - 1) == 0xff440c0400  # MAIR_EL1
    emergency, fill = readq(addr['tlb_emerg']), readq(addr['tlb_fillptr'])
    assert table < emergency < fill <= table + table_size
    assert emergency - table == fill - emergency, 'identity maps differ in allocated table size'
    for root, end_tables in ((table, emergency), (emergency, fill)):
        max_addr = max(end for _, end, _ in mappings)
        levels = (39, 30, 21, 12) if max_addr > (1 << 36) else (30, 21, 12)
        def translation(va):
            tlb = root
            for shift in levels:
                desc = readq(tlb + ((va >> shift) & 511) * 8)
                if not desc & 1:
                    return None
                if shift == 12 or desc & 3 == 1:
                    assert desc & (1 << 10), 'access flag missing'
                    mask = (1 << shift) - 1
                    return ((desc & PA_MASK & ~mask) | (va & mask), desc & ATTR_MASK)
                tlb = desc & PA_MASK
                assert root <= tlb < end_tables
            raise AssertionError('page table has no terminal descriptor')
        points = {0, 4095}
        for start, end, _ in mappings:
            points.update((start-1, start, end-1, end))
        for address in sorted(points):
            match = next(((address, att) for low, high, att in mappings if low <= address < high), None)
            assert translation(address) == match, ('AArch64 translation', hex(address), match)
