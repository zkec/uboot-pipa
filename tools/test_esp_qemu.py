#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Boot two different GRUB AArch64 EFI applications with a persistent, disposable FAT32 ESP."""
import argparse
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import time

from build_uboot import COMMIT
from common import ROOT, require


def run(*cmd, **kwargs):
    subprocess.run(cmd, check=True, **kwargs)


def build_firmware(work, upstream, jobs):
    source, build = work / 'u-boot', work / 'build'
    run('git', 'clone', '-q', '--no-hardlinks', upstream, source)
    run('git', '-C', source, 'checkout', '-q', '--detach', COMMIT)
    # Enable precisely the same explicit ESP and variable-store policy on virt.
    policy = (ROOT / 'patches/esp/0002-bind-efi-to-selected-esp.patch').read_bytes()
    require(b'CONFIG_PIPA_ESP_MENU' in policy, 'Review the test policy for this firmware revision')
    run('git', '-C', source, 'apply', '-', input=policy.replace(b'CONFIG_PIPA_ESP_MENU', b'CONFIG_ARCH_QEMU'))
    board = source / 'board/emulation/qemu-arm'
    for filename in ('pipa_esp.c', 'pipa_direct.h'):
        shutil.copy2(ROOT / 'src/pipa_menu' / filename, board)
    shutil.copy2(ROOT / 'tests/qemu_esp_adapter.c', board)
    with (board / 'Makefile').open('a') as output:
        output.write('\nobj-y += pipa_esp.o qemu_esp_adapter.o\n')
    make = ['make', '-s', '-C', source, 'O=' + str(build), 'CROSS_COMPILE=aarch64-linux-gnu-', f'-j{jobs}']
    run(*make, 'qemu_arm64_defconfig')
    run(source / 'scripts/config', '--file', build / '.config', '-e', 'EFI_RT_VOLATILE_STORE',
        '-e', 'EFI_VARIABLE_FILE_STORE', '-e', 'FAT_WRITE', '-d', 'TOOLS_KWBIMAGE', '-d', 'TOOLS_LIBCRYPTO')
    run(*make, 'olddefconfig')
    run(*make)
    return build / 'u-boot.bin'


def create_esp(work, modules):
    disk, fs = work / 'gpt.img', work / 'fat.img'
    with disk.open('xb') as output:
        output.truncate(68 << 20)
    run('sfdisk', disk, input=b'label: gpt\nstart=2048, size=131072, type=U\n', stdout=subprocess.DEVNULL)
    with fs.open('xb') as output:
        output.truncate(64 << 20)
    run('mkfs.fat', '-F', '32', fs)
    run('mmd', '-i', fs, '::/EFI', '::/EFI/BOOT', '::/EFI/debian')
    for marker, target in [('FALLBACK', '::/EFI/BOOT/BOOTAA64.EFI'), ('REGISTERED', '::/EFI/debian/grubaa64.efi')]:
        cfg, app = work / 'grub.cfg', work / 'grub.efi'
        cfg.write_text(f'echo PIPA-{marker}-GRUB\nexit\n')
        run('grub-mkimage', '-O', 'arm64-efi', '-d', modules, '-p', '/EFI', '-c', cfg,
            '-o', app, 'normal', 'echo', 'minicmd', 'part_gpt', 'fat')
        run('mcopy', '-i', fs, app, target)
    with fs.open('rb') as source, disk.open('r+b') as output:
        output.seek(1 << 20)
        shutil.copyfileobj(source, output)
    return disk


def boot(bios, disk, first):
    cmd = ['qemu-system-aarch64', '-machine', 'virt', '-cpu', 'cortex-a57', '-m', '512', '-nographic',
           '-monitor', 'none', '-nodefaults', '-serial', 'stdio', '-nic', 'none', '-bios', bios,
           '-drive', f'if=none,id=esp,format=raw,file={disk}', '-device', 'virtio-blk-device,drive=esp']
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as vm:
        pending = b''
        def send(data):
            vm.stdin.write(data)
            vm.stdin.flush()

        def wait_for(marker):
            nonlocal pending
            deadline = time.monotonic() + 35
            while marker not in pending:
                remaining = deadline - time.monotonic()
                require(remaining > 0, f'Timeout waiting for {marker!r}: {pending[-1200:]!r}')
                if not select.select([vm.stdout], [], [], remaining)[0]:
                    continue
                output = os.read(vm.stdout.fileno(), 8192)
                require(output, f'QEMU stopped before {marker!r}: {pending[-1200:]!r}')
                # U-Boot asks the serial terminal about its dimensions.
                if b'\x1b[6n' in (pending[-3:] + output):
                    send(b'\x1b[25;80R')
                pending += output
            pending = pending.split(marker, 1)[1]

        try:
            wait_for(b'Hit any key')
            send(b'\n')
            wait_for(b'=> ')
            send(b'virtio scan\n')
            wait_for(b'=> ')
            send(b'pipa_test_esp\n')
            wait_for(b'PIPA-FALLBACK-GRUB' if first else b'PIPA-REGISTERED-GRUB')
            wait_for(b'=> ')
            if first:
                for command in ('efidebug boot add -b 7 Debian virtio 0:1 /EFI/debian/grubaa64.efi',
                                'efidebug boot order 7'):
                    send(command.encode() + b'\n')
                    wait_for(b'=> ')
        finally:
            vm.terminate()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / '.build/u-boot-esp-source',
                        help='Local checkout containing the pinned U-Boot commit')
    parser.add_argument('--grub-modules', type=Path, default=Path('/usr/lib/grub/arm64-efi'),
                        help='arm64-efi modules matching the installed grub-mkimage version')
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='pipa-esp-qemu-') as tmp:
        work = Path(tmp)
        bios = build_firmware(work, args.source.resolve(), args.jobs)
        disk = create_esp(work, args.grub_modules.resolve())
        boot(bios, disk, first=True)
        boot(bios, disk, first=False)
    print('PASS fallback GRUB and persistent Boot0007 in a fresh AArch64 QEMU process')
