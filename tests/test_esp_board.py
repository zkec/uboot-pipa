# SPDX-License-Identifier: GPL-3.0-only
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from common import Error
from esp_board import validate_storage_tree
from make_test_inputs import LINUX_DTS


@unittest.skipUnless(shutil.which('dtc'), 'dtc required')
class EspBoardTest(unittest.TestCase):
    def check_tree(self, dts):
        tree = subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb'], input=dts.encode(),
                              capture_output=True, check=True).stdout
        validate_storage_tree(tree)

    def test_enabled_pipa_storage_tree(self):
        self.check_tree(LINUX_DTS)

    def test_peripheral_usb_does_not_substitute_for_ufs(self):
        with self.assertRaisesRegex(Error, 'controller'):
            self.check_tree(LINUX_DTS.replace('qcom,sm8250-ufshc', 'snps,dwc3'))

    def test_disabled_controller_parent(self):
        with self.assertRaisesRegex(Error, 'controller'):
            self.check_tree(LINUX_DTS + '&{/soc@0} { status="disabled"; };')

    def test_disabled_ufs_phy(self):
        with self.assertRaisesRegex(Error, 'disabled'):
            self.check_tree(LINUX_DTS + '&phy { status="disabled"; };')

    def test_wrong_phy_reference_clock(self):
        with self.assertRaisesRegex(Error, 'qref'):
            self.check_tree(LINUX_DTS.replace('<&gcc 148>', '<&gcc 166>'))

    def test_swapped_phy_clocks(self):
        with self.assertRaisesRegex(Error, 'clock order'):
            self.check_tree(LINUX_DTS.replace('"ref","ref_aux","qref"', '"qref","ref_aux","ref"'))

    def test_dangling_clock_provider(self):
        with self.assertRaisesRegex(Error, 'provider'):
            self.check_tree(LINUX_DTS.replace('<&gcc 171>', '<0x12345 171>'))

    def test_wrong_host_reset(self):
        with self.assertRaisesRegex(Error, 'host reset'):
            self.check_tree(LINUX_DTS.replace('<&gcc 33>', '<&gcc 32>'))

    def test_incorrect_dma_stream(self):
        with self.assertRaisesRegex(Error, 'stream IDs'):
            self.check_tree(LINUX_DTS.replace('<&smmu 0x4e0 0>', '<&smmu 0x4e1 0>'))

    def test_wrong_smmu_instance(self):
        with self.assertRaisesRegex(Error, 'apps SMMU'):
            self.check_tree(LINUX_DTS.replace('reg=<0 0x15000000 0', 'reg=<0 0x3da0000 0'))
