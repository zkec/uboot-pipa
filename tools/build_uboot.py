#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build the experimental Pipa U-Boot menu from an isolated pinned checkout.

--source can name an existing local U-Boot git repository. It is read only:
we clone its objects and check out the pinned commit under .build/. No tablet
is accessed and no boot image is flashed by this command.
"""
import argparse
import os
from pathlib import Path
import shutil
import tempfile
import subprocess
from common import ROOT, require, run, save_json, digest

COMMIT = '5508406582f6f7120dce0c4b3059819a41788db2'
FORBIDDEN = ('FASTBOOT', 'FASTBOOT_FLASH', 'USB', 'USB_GADGET',
             'MMC', 'NVME', 'SATA', 'IDE', 'MTD', 'DFU',
             'CMD_USB_MASS_STORAGE', 'ENV_IS_IN_MMC', 'ENV_IS_IN_FLASH',
             'ENV_IS_IN_SPI_FLASH', 'ENV_IS_IN_FAT', 'ENV_IS_IN_EXT4',
             'EXT4_WRITE', 'ARMV8_SWITCH_TO_EL1')


def apply_series(source, patches):
    """Reproduce the series from pristine pinned files, including upgrade builds."""
    paths = sorted({line[6:] for patch in patches for line in patch.read_text().splitlines()
                    if line.startswith('+++ b/')})
    with tempfile.TemporaryDirectory() as temp:
        tree = Path(temp)
        versions = {}
        for name in paths:
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = subprocess.check_output(['git', '-C', source, 'show', COMMIT + ':' + name])
            path.write_bytes(data)
            versions[name] = {data}
        for patch in patches:
            run(['git', 'apply', patch], cwd=tree)
            for name in paths:
                versions[name].add((tree / name).read_bytes())
        for name in paths:
            require((source / name).read_bytes() in versions[name],
                    'Unexpected edits in the isolated U-Boot checkout: ' + name)
        for name in paths:
            data = (tree / name).read_bytes()
            if (source / name).read_bytes() != data:
                (source / name).write_bytes(data)


def main(a):
    source = ROOT / '.build/u-boot-esp-source'
    out = ROOT / '.build/u-boot-esp'
    out.mkdir(parents=True, exist_ok=True)
    if not source.exists():
        if a.source:
            local = a.source.resolve()
            require(local.is_dir() and local != source.resolve(), 'Invalid local source')
            require(run(['git', '-C', local, 'cat-file', '-t', COMMIT]).strip() == 'commit',
                    'Local source does not contain the pinned revision')
            run(['git', 'clone', '--shared', '--no-checkout', '--', local, source], timeout=600)
            run(['git', '-C', source, 'checkout', '--detach', COMMIT], timeout=600)
        else:
            run(['git', 'clone', '--depth', '1', '--branch', 'v2026.10',
                 a.repository, source], timeout=600)
    require(run(['git', '-C', source, 'rev-parse', 'HEAD']).strip() == COMMIT,
            'Wrong U-Boot revision')
    patches = sorted((ROOT / 'patches').glob('*.patch')) + sorted((ROOT / 'patches/esp').glob('*.patch'))
    inputs = [*patches, ROOT / 'configs/pipa.config', ROOT / 'configs/pipa.env',
              *sorted((ROOT / 'src/pipa_menu').glob('*')), ROOT / 'assets/menu-art.h',
              ROOT / 'assets/menu-render.h']
    expected_sources = {str(p.relative_to(ROOT)): digest(p) for p in inputs if p.is_file()}
    apply_series(source, patches)
    for f in (ROOT / 'src/pipa_menu').glob('*'):
        if f.is_file():
            shutil.copy2(f, source / 'cmd' / f.name)
    ui = source / 'cmd/pipa-menu-ui'
    ui.mkdir(exist_ok=True)
    for name in ('menu-art.h', 'menu-render.h'):
        shutil.copy2(ROOT / 'assets' / name, ui / name)
    makefile = source / 'cmd/Makefile'
    text = makefile.read_text()
    anchor = '# PIPA-BOOT-MENU-BEGIN\n'
    end_marker = '# PIPA-BOOT-MENU-END\n'
    additions = anchor + 'obj-y += pipa_android.o pipa_esp.o pipa_esp_memory.o pipa_esp_mmu.o pipa_menu.o pipa_power.o pipa_direct.o pipa_entry.o\n' + end_marker
    if anchor in text:
        head, tail = text.split(anchor, 1)
        _, tail = tail.split(end_marker, 1)
        makefile.write_text(head + additions + tail)
    else:
        makefile.write_text(text + '\n' + additions)
    shutil.copy2(ROOT / 'configs/pipa.env', source / 'board/qualcomm/pipa-test.env')
    # Always apply the repository's config, including when rebuilding.
    shutil.copy2(ROOT / 'configs/pipa.config', out / '.config')
    env = dict(os.environ, SOURCE_DATE_EPOCH='0')
    base = ['make', '-C', str(source), 'O=' + str(out), 'CROSS_COMPILE=' + a.cross_compile]
    subprocess.run(base + ['olddefconfig'], env=env, check=True)
    config = (out / '.config').read_text()
    for name in FORBIDDEN:
        require('CONFIG_' + name + '=y' not in config,
                'Unexpected enabled firmware/storage feature: ' + name)
    for name in ('ENV_IS_NOWHERE', 'CLK_QCOM_SM8250', 'PINCTRL_QCOM_SM8250',
                 'PIPA_ESP_MENU', 'EFI_LOADER', 'CMD_BOOTEFI_BOOTMGR', 'EFI_PARTITION',
                 'PARTITION_TYPE_GUID', 'PARTITION_UUIDS', 'FS_FAT', 'FAT_WRITE',
                 'EFI_VARIABLE_FILE_STORE', 'EFI_RT_VOLATILE_STORE', 'SCSI', 'UFS',
                 'UFS_QCOM', 'PHY_QCOM_QMP_UFS', 'QCOM_HYP_SMMU', 'LMB_ARCH_MEM_MAP',
                 'PIPA_DIRECT_MENU', 'SAVE_PREV_BL_FDT_ADDR', 'BUTTON_GPIO', 'BUTTON_QCOM_PMIC', 'QCOM_PMIC_GPIO', 'VIDEO_SIMPLE'):
        require('CONFIG_' + name + '=y' in config, 'Required feature missing: ' + name)
    require('CONFIG_DEFAULT_DEVICE_TREE="qcom/sm8250-xiaomi-pipa"' in config,
            'Wrong default device tree')
    subprocess.run(base + ['-j' + str(a.jobs)], env=env, check=True)
    require(expected_sources == {str(p.relative_to(ROOT)): digest(p)
                                 for p in inputs if p.is_file()},
            'Source changed during the build; rebuild before using this output')
    save_json(out / 'build-manifest.json', {
        'device': 'pipa', 'commit': COMMIT, 'slot_switch': False,
        'experimental': True, 'hardware_tested': False,
        'pipa_efi_identity_mmu': True, 'esp_bundle_version': 1,
        'u_boot_sha256': digest(out / 'u-boot-nodtb.bin'),
        'patches_sha256': {p.name: digest(p) for p in patches}, 'config_sha256': digest(out / '.config'),
        'source_hashes': expected_sources,
    })
    print('Built experimental, hardware-untested', out / 'u-boot-nodtb.bin')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--cross-compile', default='aarch64-linux-gnu-')
    p.add_argument('--repository', default='https://github.com/u-boot/u-boot.git')
    p.add_argument('--source', type=Path,
                   help='Use a local git object source without modifying its working tree')
    a = p.parse_args()
    require(1 <= a.jobs <= 128, 'Invalid jobs')
    main(a)
