"""Read-only real snapshot comparison: exact section reuse and isolated Git pack."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import time
import subprocess
import zlib
from fsi_checkpoint import canonical
from fsi_checkpoint import restore, partition_chunks, semantic_delta, apply_delta, pack

def pack_size(blobs,root):
    subprocess.run(["git","init","-q",str(root)],check=True)
    ids=set()
    for raw in blobs:
        ids.add(subprocess.check_output(["git","-C",str(root),"hash-object","-w","--stdin"],input=raw).strip())
    packed=subprocess.check_output(["git","-C",str(root),"pack-objects","--stdout","--delta-base-offset"],
                                  input=b"\n".join(sorted(ids))+b"\n",timeout=60)
    return len(packed)

def run(previous,current):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);a,b=root/"prior.json",root/"new.json"
        restore(previous,a);restore(current,b)
        old,new=a.read_bytes(),b.read_bytes()
        started=time.monotonic()
        operations=semantic_delta(json.loads(old),json.loads(new))
        raw_delta=canonical(operations)
        if canonical(apply_delta(json.loads(old),json.loads(raw_delta)))+b"\n"!=new:
            raise ValueError("semantic delta roundtrip mismatch")
        base_z=zlib.compress(old,6);delta_z=zlib.compress(raw_delta,6)
        print(json.dumps({"mode":"READ_ONLY","semantic_delta_bytes":len(raw_delta),
                          "compressed_base_bytes":len(base_z),"compressed_delta_bytes":len(delta_z),
                          "two_snapshot_delta_git_pack_bytes":pack_size([base_z,delta_z],root/"delta"),
                          "two_snapshot_raw_base_delta_git_pack_bytes":pack_size([old,raw_delta],root/"rawdelta"),
                          "exact_sha256":hashlib.sha256(new).hexdigest(),
                          "elapsed_seconds":round(time.monotonic()-started,4)},sort_keys=True))
        from unittest.mock import patch
        import fsi_checkpoint as codec
        store=root/"roundtrip";store.mkdir();(store/"latest.json").write_text("{}")
        (store/"state.json").write_bytes(old)
        with patch.object(codec,"SPLIT_AT",1),patch.object(codec,"ANCHOR_AT",2):
            pack(b,store)
            target=root/"restored.json"
            if restore(store,target)!="SHA256_VERIFIED" or target.read_bytes()!=new:
                raise ValueError("actual transport roundtrip mismatch")
            m=json.loads((store/"checkpoint.json").read_text())
            print("VERIFIED_REAL_DELTA_TRANSPORT",json.dumps({"layout":m.get("layout"),
                  "raw_bytes":len(new),"active_transport_bytes":sum(x.stat().st_size for x in (store/"checkpoint").glob("*.bin")),
                  "sha256":m["state"]["sha256"]},sort_keys=True))
        old_parts,new_parts=partition_chunks(old),partition_chunks(new)
        if not old_parts or not new_parts:
            print(json.dumps({"mode":"READ_ONLY","status":"PARTITION_FALLBACK","previous_bytes":len(old),"current_bytes":len(new)}))
            return
        old_ids={hashlib.sha256(x).hexdigest() for _,x in old_parts}
        fresh={hashlib.sha256(x).hexdigest():len(x) for _,x in new_parts}
        total=sum(fresh.values())
        unique=sum(v for k,v in fresh.items() if k not in old_ids)
        print(json.dumps({"mode":"READ_ONLY","previous_bytes":len(old),"current_bytes":len(new),
                          "partition_chunks":len(new_parts),"new_raw_chunk_bytes":unique,
                          "reused_raw_chunk_bytes":total-unique,"transport_bytes":total,
                          "exact_sha256":hashlib.sha256(new).hexdigest(),
                          "two_snapshot_raw_git_pack_bytes":pack_size([old,new],root/"raw"),
                          "two_snapshot_partition_git_pack_bytes":pack_size([x for _,x in old_parts+new_parts],root/"parts"),
                          "elapsed_seconds":round(time.monotonic()-started,4),
                          "isolated_pack_not_full_repository_savings":True},sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("previous",type=Path);p.add_argument("current",type=Path)
    a=p.parse_args();run(a.previous,a.current)
