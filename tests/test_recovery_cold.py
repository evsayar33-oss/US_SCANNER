import tempfile,unittest,shutil
from pathlib import Path
import recovery_storage as S
import recovery_cold as C

class FakeRelease:
    def __init__(self,corrupt=False):self.corrupt=corrupt
    def publish(self,tag,pack,manifest,tmp):
        p=tmp/"readback.zip";shutil.copyfile(pack,p)
        if self.corrupt:p.write_bytes(b"bad")
        return p

class Cold(unittest.TestCase):
    def test_exact_remote_verification_then_no_duplicate_hot_write(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);key="a"*64;obj={"result":[1,2,3]*200}
            r=S.preserve(root,key,obj);p=next((root/"receipts").glob("*.gz"))
            with self.assertRaises(ValueError):C.seal(root,[p],FakeRelease(True),tag="strategy-recovery-archive-2026-12")
            self.assertTrue(p.exists())
            self.assertFalse(list((root/"cold").glob("*")))
            proof=C.seal(root,[p],FakeRelease(),tag="strategy-recovery-archive-2026-12")
            self.assertEqual(proof["status"],"REMOTE_VERIFIED")
            self.assertFalse(p.exists())
            self.assertEqual(S.preserve(root,key,obj)["added_bytes"],0)
            self.assertEqual(S.cold_members(root)[p.name][1]["name"],p.name)
            S._cold_members.cache_clear()
