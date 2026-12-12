from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts import fsi_checkpoint as c

class Checkpoints(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.store=self.root/"store"
        self.store.mkdir()
        (self.store/"latest.json").write_text('{"status":"research"}')
        self.source=self.root/"input.json"
        self.output=self.root/"output.json"
        self.source.write_bytes(b'{"positive":[1],"negative":[-1],"pending":[2]}\n')
        p=patch.object(c,"require_capacity")
        p.start()
        self.addCleanup(p.stop)

    def test_legacy_and_small_roundtrip(self):
        (self.store/"state.json").write_bytes(self.source.read_bytes())
        self.assertEqual(c.restore(self.store,self.output),"LEGACY_UNSEALED")
        c.pack(self.source,self.store)
        self.assertEqual(c.restore(self.store,self.output),"SHA256_VERIFIED")
        self.assertEqual(self.source.read_bytes(),self.output.read_bytes())

    def test_split_reuse_and_shrink(self):
        with patch.object(c,"SPLIT_AT",8),patch.object(c,"SHARD_BYTES",8):
            c.pack(self.source,self.store)
            self.assertFalse((self.store/"state.json").exists())
            p=self.store/"checkpoint/part-000000.bin"
            mtime=p.stat().st_mtime_ns
            c.pack(self.source,self.store)
            self.assertEqual(p.stat().st_mtime_ns,mtime)
            self.assertEqual(c.restore(self.store,self.output),"SHA256_VERIFIED")
            self.assertEqual(self.output.read_bytes(),self.source.read_bytes())
            p.write_bytes(b"bad")
            with self.assertRaises(ValueError):c.restore(self.store,self.output)
            self.source.write_bytes(b"{}\n")
            c.pack(self.source,self.store)
            self.assertFalse(p.exists())
            self.assertEqual(c.restore(self.store,self.output),"SHA256_VERIFIED")


    def test_partition_roundtrip_reuse_and_shrink(self):
        import json
        with patch.object(c,"SPLIT_AT",8),patch.object(c,"ANCHOR_AT",9),patch.object(c,"SECTION_MIN",32),patch.object(c,"SHARD_BYTES",512):
            data={"active":{f"r{i}":{"status":"pending","value":i} for i in range(40)},
                  "positive":{"never-drop":[1,2]},"negative":{"history":[-1]}}
            raw=c.canonical(data)+b"\n"
            self.source.write_bytes(raw)
            c.pack(self.source,self.store)
            first=json.loads((self.store/"checkpoint.json").read_text())
            self.assertEqual(first["layout"],c.PARTITION_LAYOUT)
            self.assertEqual(c.restore(self.store,self.output),"SHA256_VERIFIED")
            self.assertEqual(self.output.read_bytes(),raw)
            data["active"]["r0"]["value"]=10000
            revised=c.canonical(data)+b"\n";self.source.write_bytes(revised)
            c.pack(self.source,self.store)
            second=json.loads((self.store/"checkpoint.json").read_text())
            before={p["path"] for p in first["parts"]};after={p["path"] for p in second["parts"]}
            self.assertTrue(before&after)
            self.assertLess(len(after-before),len(after))
            self.assertEqual(c.restore(self.store,self.output),"SHA256_VERIFIED")
            self.assertEqual(self.output.read_bytes(),revised)
            (self.store/second["parts"][0]["path"]).write_bytes(b"corrupt")
            with self.assertRaises(ValueError):c.restore(self.store,self.output)
            self.source.write_bytes(b"{}\n");c.pack(self.source,self.store)
            self.assertFalse(list((self.store/"checkpoint").glob("chunk-*.bin")))
            self.assertEqual(c.restore(self.store,self.output),"SHA256_VERIFIED")

    def test_noncanonical_partition_falls_back_to_fixed(self):
        with patch.object(c,"SPLIT_AT",8),patch.object(c,"ANCHOR_AT",9),patch.object(c,"SHARD_BYTES",8):
            self.source.write_bytes(b'{"z": 2, "a":1}\n')
            c.pack(self.source,self.store)
            self.assertTrue((self.store/"checkpoint/part-000000.bin").exists())
            self.assertEqual(c.restore(self.store,self.output),"SHA256_VERIFIED")
            self.assertEqual(self.output.read_bytes(),self.source.read_bytes())

    def test_corruption_and_receipt(self):
        rel="receipts/2026-12/123-1.json"
        receipt=self.store/rel
        receipt.parent.mkdir(parents=True)
        receipt.write_bytes(b'{"settled":[1]}')
        c.pack(self.source,self.store,rel)
        receipt.write_bytes(b'{"settled":[]}')
        with self.assertRaises(ValueError):c.restore(self.store,self.output)
        receipt.write_bytes(b'{"settled":[1]}')
        (self.store/"latest.json").write_text("{}")
        with self.assertRaises(ValueError):c.restore(self.store,self.output)

    def test_missing_manifest_is_not_legacy(self):
        (self.store/"checkpoint").mkdir()
        (self.store/"state.json").write_bytes(self.source.read_bytes())
        with self.assertRaises(ValueError):c.restore(self.store,self.output)

class Capacity(unittest.TestCase):
    def test_memory_bound(self):
        with tempfile.TemporaryDirectory() as d,patch.object(c,"memory_available",return_value=1):
            with self.assertRaises(ValueError):c.require_capacity(100,Path(d))
    def test_unknown_large_and_hard_bound(self):
        with tempfile.TemporaryDirectory() as d,patch.object(c,"memory_available",return_value=None):
            with self.assertRaises(ValueError):c.require_capacity(c.SPLIT_AT+1,Path(d))
            with self.assertRaises(ValueError):c.require_capacity(c.MAX_BYTES+1,Path(d))
