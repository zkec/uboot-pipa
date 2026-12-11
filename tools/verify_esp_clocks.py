#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Run the linked SM8250 clock driver against emulated GCC registers."""
import argparse
from pathlib import Path
import re
import struct
import subprocess

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm64_const import UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0, UC_ARM64_REG_X1

from common import ROOT, require


def member_offset(elf, member, header):
    debug = subprocess.check_output(['llvm-dwarfdump', '--name=' + member, elf], text=True)
    for block in debug.split('DW_TAG_member')[1:]:
        match = re.search(r'DW_AT_data_member_location\s+\((0x[0-9a-f]+)\)', block)
        if header + '"' in block and match:
            return int(match[1], 16)
    raise RuntimeError(f'Missing debug layout for {header}:{member}')


def verify(build):
    elf = build / 'u-boot'
    listing = subprocess.check_output(['llvm-nm', '-n', elf], text=True)
    symbols = {parts[2]: int(parts[0], 16) for line in listing.splitlines()
               if len(parts := line.split()) == 3}
    base = symbols['_start']
    image = (build / 'u-boot-nodtb.bin').read_bytes()
    u = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    u.mem_map(base, (len(image) + 4095) & ~4095)
    u.mem_write(base, image)
    mmio = 0x100000
    ram = 0x200000
    u.mem_map(mmio, 0x90000)
    u.mem_map(ram, 0x4000)
    handle, device, private, stop = (ram + n for n in (0, 0x100, 0x300, 0x800))

    def ptr(address, value):
        u.mem_write(address, struct.pack('<Q', value))

    # Construct only the device-model objects normally supplied by U-Boot.
    ptr(handle + member_offset(elf, 'dev', '/include/clk.h'), device)
    id_offset = member_offset(elf, 'id', '/include/clk.h')
    ptr(device + member_offset(elf, 'priv_', '/include/dm/device.h'), private)
    ptr(private + member_offset(elf, 'base', '/drivers/clk/qcom/clock-qcom.h'), mmio)
    ptr(private + member_offset(elf, 'data', '/drivers/clk/qcom/clock-qcom.h'), symbols['sm8250_gcc_data'])

    def skip_delay_or_message(uc, _address, _size, _arg):
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_LR))

    for name in ('udelay', 'printf'):
        addr = symbols[name]
        u.hook_add(UC_HOOK_CODE, skip_delay_or_message, begin=addr, end=addr)

    writes = []
    u.hook_add(UC_HOOK_MEM_WRITE, lambda uc, kind, addr, size, value, arg: writes.append((addr, size, value)),
               begin=mmio, end=mmio + 0x8ffff)

    def call(name, arg, arg2=0):
        writes.clear()
        u.reg_write(UC_ARM64_REG_X0, arg)
        u.reg_write(UC_ARM64_REG_X1, arg2)
        u.reg_write(UC_ARM64_REG_SP, ram + 0x4000)
        u.reg_write(UC_ARM64_REG_LR, stop)
        u.emu_start(symbols[name], stop, count=100000)
        require(u.reg_read(UC_ARM64_REG_PC) == stop, f'{name} did not return')
        return u.reg_read(UC_ARM64_REG_X0)

    for cfg, clock, expected in ((0x60f, 171, 37500000), (0x607, 171, 75000000),
                                 (0x107, 171, 150000000), (0x103, 171, 300000000),
                                 (0x502, 171, -34), (0x103, 10, -38)):
        ptr(handle + id_offset, clock)
        u.mem_write(mmio + 0x77088, struct.pack('<I', cfg))
        result = call('sm8250_get_rate', handle)
        require(result == expected % (1 << 64) and not writes, f'Bad rate for RCG {cfg:#x}, ID {clock}')

    # Linux's SM8250 binding assigns GCC_UFS_1X_CLKREF_EN ID 148.
    gate = mmio + 0x8c000
    for initial, expected in ((0x12, 0), (0x80000000, -16)):
        u.mem_write(gate, struct.pack('<I', initial))
        result = call('qcom_gate_clk_en', private, 148)
        require(result & 0xffffffff == expected % (1 << 32) and writes == [(gate, 4, initial | 1)],
                f'Unexpected qref gate result for {initial:#x}')

    print('PASS 8 SM8250 clock cases with mocked MMIO and the linked firmware')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, default=ROOT / '.build/u-boot-esp')
    verify(parser.parse_args().build)
