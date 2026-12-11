# SPDX-License-Identifier: GPL-3.0-only
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
class VerifierModeTests(unittest.TestCase):
    def test_optimized_python_never_certifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            report=Path(tmp)/'report.json';original='{"direct_entry_qa_passed":false}\n';report.write_text(original)
            p=subprocess.run([sys.executable,'-O',ROOT/'tools/verify_arm64.py','--directory',tmp],text=True,capture_output=True)
            self.assertNotEqual(p.returncode,0)
            self.assertIn('Refusing optimized Python',p.stderr)
            self.assertEqual(report.read_text(),original)
            self.assertFalse((Path(tmp)/'qa.json').exists())
