# SPDX-License-Identifier: GPL-3.0-only
"""Compile the actual reboot guard and exercise synthetic DTBs without PMIC I/O."""
import ctypes
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PmicPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('cc') or not shutil.which('dtc'):
            raise unittest.SkipTest('PMIC policy tests need a host C compiler and dtc')
        cls.temp = tempfile.TemporaryDirectory(prefix='pipa-pmic-policy-')
        cls.work = Path(cls.temp.name)
        harness = cls.work / 'policy.c'
        harness.write_text('''#include <string.h>
#include <libfdt.h>
#include "pipa-reboot-policy.h"
int inspect(const void *fdt) { return pipa_reboot_pmic_node(fdt); }
int reason(int old) { return (old & ~PIPA_PON_REASON_MASK) | PIPA_PON_BOOTLOADER_VALUE; }
int address(void) { return PIPA_PON_REASON_REG; }
''')
        libfdt = ROOT / 'vendor/libfdt'
        subprocess.run(['cc', '-shared', '-fPIC', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-I' + str(libfdt), '-I' + str(ROOT / 'src/pipa_menu'),
                        str(harness), str(libfdt / 'fdt.c'), str(libfdt / 'fdt_ro.c'),
                        '-o', str(cls.work / 'policy.so')], check=True, capture_output=True)
        cls.lib = ctypes.CDLL(str(cls.work / 'policy.so'))
        cls.lib.inspect.argtypes = [ctypes.c_void_p]
        cls.lib.inspect.restype = ctypes.c_int
        cls.lib.reason.argtypes = [ctypes.c_int]
        cls.lib.reason.restype = ctypes.c_int
        cls.lib.address.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def inspect(self, *, root='"xiaomi,pipa", "qcom,sm8250"',
                pmic='"qcom,pm8150", "qcom,spmi-pmic"',
                sid='0 0', pon='"qcom,pm8998-pon"', address='0x800',
                mode='mode-bootloader=<2>;', pmic_status='', pon_status='', extra=''):
        source = f'''/dts-v1/;
/ {{ compatible={root}; #address-cells=<1>; #size-cells=<0>;
 spmi {{ #address-cells=<2>; #size-cells=<0>;
  pmic@0 {{ compatible={pmic}; reg=<{sid}>; {pmic_status}
   #address-cells=<1>; #size-cells=<0>;
   pon@800 {{ compatible={pon}; reg=<{address}>; {mode} {pon_status} }};
   {extra}
  }};
 }};
}};
'''
        result = subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb'],
                                input=source.encode(), capture_output=True, check=True)
        buf = ctypes.create_string_buffer(result.stdout)
        return self.lib.inspect(buf)

    def test_upstream_pipa_path(self):
        self.assertGreater(self.inspect(), 0)
        self.assertEqual(self.lib.address(), 0x88f)

    def test_reason_preserves_only_reserved_bit_zero(self):
        for old in range(256):
            self.assertEqual(self.lib.reason(old), (old & 1) | 4)

    def test_wrong_device_or_soc_refused(self):
        for root in ['"xiaomi,sheng", "qcom,sm8550"', '"xiaomi,pipa"',
                     '"qcom,kona"', '"xiaomi,pipa", "qcom,sm8550"']:
            with self.subTest(root=root):
                self.assertLess(self.inspect(root=root), 0)

    def test_wrong_pmic_binding_refused(self):
        for pmic in ['"qcom,pm8550", "qcom,spmi-pmic"', '"qcom,pm8150"']:
            with self.subTest(pmic=pmic):
                self.assertLess(self.inspect(pmic=pmic), 0)
        for sid in ['1 0', '0 1', '0']:
            with self.subTest(sid=sid):
                self.assertLess(self.inspect(sid=sid), 0)

    def test_changed_register_or_mode_refused(self):
        self.assertLess(self.inspect(address='0x7100'), 0)
        self.assertLess(self.inspect(address='0x800 0x100'), 0)
        self.assertLess(self.inspect(mode=''), 0)
        self.assertLess(self.inspect(mode='mode-bootloader=<1>;'), 0)
        self.assertLess(self.inspect(pon='"qcom,qpnp-power-on"'), 0)

    def test_disabled_device_and_ambiguous_path_refused(self):
        self.assertLess(self.inspect(pon_status='status="disabled";'), 0)
        self.assertLess(self.inspect(pmic_status='status="disabled";'), 0)
        self.assertLess(self.inspect(extra='other { compatible="qcom,pm8998-pon"; };'), 0)
        self.assertGreater(self.inspect(pon_status='status="okay";'), 0)
