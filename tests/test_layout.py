# SPDX-License-Identifier: GPL-3.0-only
import pathlib
import shutil
import sys
import tempfile
import unittest
from dataclasses import replace
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'tools'))
from common import Error
from build_menu import build_bundle
from formats import android_boot
from make_test_inputs import create,PLAN
from layout import validate
from fdt import prepare_control,properties

@unittest.skipUnless(shutil.which('dtc'),'dtc required for actual DT parser cases')
class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name)/'inputs';create(self.root)
        self.android=(self.root/'android-handoff.dtb').read_bytes();self.native=(self.root/'linux/linux.dtb').read_bytes()
        self.image_size=0x1000000
    def tearDown(self):self.tmp.cleanup()
    def check(self,plan=None,android=None):return validate(plan or PLAN,android or self.android,self.native,self.image_size)
    def test_valid(self):self.assertEqual(self.check()['android_load'],0xa0000000)
    def test_empty_stock_ramdisk_uses_abl_handoff(self):
        stock = replace(android_boot((self.root/'android.img').read_bytes()), ramdisk=b'')
        without_initrd = self.android.replace(b'linux,initrd-', b'unused,entry-')
        for reference, required in ((self.android, 1), (without_initrd, 0)):
            with self.subTest(required=required):
                _, directory = build_bundle(b'', stock, self.check(), self.native, reference)
                self.assertEqual(directory['android_requires_initrd'], required)
    def test_overlap(self):
        p=dict(PLAN,linux_dtb=PLAN['control_dtb'])
        with self.assertRaisesRegex(Error,'overlap'):self.check(p)
    def test_reserved(self):
        p=dict(PLAN,linux_dtb='0x86000000')
        with self.assertRaisesRegex(Error,'reserved'):self.check(p)
    def test_fixed_windows_without_dt_reservations(self):
        for address in ('0x80860000', '0x80900000'):
            with self.subTest(address=address), self.assertRaisesRegex(Error, 'reserved'):
                self.check(dict(PLAN, control_dtb=address))
    def test_non_ram(self):
        p=dict(PLAN,linux_dtb='0x100000000')
        with self.assertRaisesRegex(Error,'reported Android RAM'):self.check(p)
    def test_ramdisk(self):
        p=dict(PLAN,linux_dtb='0xb6000000')
        with self.assertRaisesRegex(Error,'ramdisk'):self.check(p)
    def test_small_arena(self):
        with self.assertRaisesRegex(Error,'128 MiB'):self.check(dict(PLAN,uboot_arena_size='0x1000000'))
    def test_foreign(self):
        with self.assertRaisesRegex(Error,'SM8250'):self.check(android=self.android.replace(b'qcom,kona\0',b'qcom,evil\0'))
    def test_no_default_or_extra(self):
        with self.assertRaisesRegex(Error,'missing'):self.check({'schema':2,'device':'pipa'})
        with self.assertRaisesRegex(Error,'Unknown'):self.check(dict(PLAN,magic='0x1'))
    def test_arena_alignment_and_upper_limit(self):
        for p in (dict(PLAN,uboot_arena_start='0xc0001000'),dict(PLAN,uboot_arena_size='0x20200000')):
            with self.assertRaises(Error):self.check(p)
    def test_fake_splash_reservation(self):
        fake=self.android.replace(b'cont_splash_region@9c000000',b'fake_secure_region@9c000000')
        with self.assertRaisesRegex(Error,'identified pipa splash'):self.check(android=fake)
    def test_native_zero_memory_placeholder(self):
        dts=(self.root/'linux/linux.dts').read_text().replace('reg=<0 0x80000000 0 0x80000000>', 'reg=<0 0x80000000 0 0>')
        (self.root/'placeholder.dts').write_text(dts)
        from common import run
        run(['dtc','-I','dts','-O','dtb','-o',self.root/'placeholder.dtb',self.root/'placeholder.dts'])
        native=(self.root/'placeholder.dtb').read_bytes()
        validate(PLAN,self.android,native,self.image_size)
    def test_control_keeps_linux_hardware(self):
        work=pathlib.Path(self.tmp.name)/'work';work.mkdir();p=self.check()
        control=prepare_control(self.native,work,'dtc',p,self.android)
        props=properties(control)
        self.assertEqual(props[('/chosen/framebuffer','width')],(1800).to_bytes(4,'big'))
        self.assertEqual(props[('/chosen/framebuffer','height')],(2880).to_bytes(4,'big'))
        self.assertNotIn(('/chosen','bootargs'),props)
        self.assertNotIn(('/chosen','linux,initrd-start'),props)
        self.assertEqual(props[('/reserved-memory/trusted@86000000','reg')],properties(self.native)[('/reserved-memory/trusted@86000000','reg')])

if __name__=='__main__':unittest.main()
