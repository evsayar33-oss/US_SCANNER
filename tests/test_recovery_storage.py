import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from collections import namedtuple
import recovery_storage as s

class Storage(unittest.TestCase):
    def test_lossless_duplicate_and_old_format(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);key="a"*64;obj={"result":[{"x":1,"label":"negative"}]*100}
            r=s.preserve(root,key,obj)
            self.assertLess(r["added_bytes"],r["raw_bytes"])
            self.assertEqual(s.preserve(root,key,obj)["added_bytes"],0)
            p=next(root.glob("receipts/*.gz"))
            self.assertEqual(s.read_receipt(p,r["receipt_sha"]),obj)
            p.write_bytes(b"bad")
            with self.assertRaises((ValueError,OSError)):s.preserve(root,key,obj)
            key="b"*64
            old=root/"receipts"/(key+"-"+s.identity(obj)+".json")
            old.write_bytes(s.canonical(obj))
            self.assertEqual(s.preserve(root,key,obj)["added_bytes"],0)
            self.assertTrue(old.exists())

    def test_free_disk_gate_and_no_delete(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);old=root/"old.json";old.write_text("unchanged")
            disk=namedtuple("Disk","total used free")(10*s.GIB,10*s.GIB-1,1)
            with patch.object(s.shutil,"disk_usage",return_value=disk):
                self.assertEqual(s.inspect(root)["status"],"DEFERRED_STORAGE")
                with self.assertRaises(OSError):s.preserve(root,"a"*64,{"x":1})
            self.assertEqual(old.read_text(),"unchanged")
