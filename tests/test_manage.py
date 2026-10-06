import os
import subprocess
import sys
import tempfile
import unittest
class InitializationTest(unittest.TestCase):
    def test_noninteractive_password_entry_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=subprocess.run([sys.executable,'-m','app.manage','init-admin'],stdin=subprocess.DEVNULL,capture_output=True,text=True,env=dict(os.environ,NAS_DATA=tmp))
            self.assertEqual(result.returncode,1)
            self.assertIn('[ERROR]',result.stdout)
            self.assertIn('交互终端',result.stdout)
if __name__=='__main__':unittest.main()
