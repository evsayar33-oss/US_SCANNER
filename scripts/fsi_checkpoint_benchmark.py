"""One-off read-only benchmark; measures exact raw chunk reuse, not Git pack savings."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import time
from fsi_checkpoint import restore, pack, anchored_chunks

def run(previous, current):
    with tempfile.TemporaryDirectory() as tmp:
        a,b=Path(tmp)/"prior.json",Path(tmp)/"new.json"
        restore(previous,a);restore(current,b)
        old,new=a.read_bytes(),b.read_bytes()
        started=time.monotonic()
        old_ids={hashlib.sha256(x).hexdigest() for x in anchored_chunks(old)}
        chunks=list(anchored_chunks(new))
        unique=sum(len(x) for x in chunks if hashlib.sha256(x).hexdigest() not in old_ids)
        if b"".join(chunks)!=new:
            raise ValueError("chunk reconstruction changed source bytes")
        print(json.dumps({"mode":"READ_ONLY","previous_bytes":len(old),"current_bytes":len(new),
                          "anchor_chunks":len(chunks),"new_raw_chunk_bytes":unique,
                          "reused_raw_chunk_bytes":len(new)-unique,
                          "exact_sha256":hashlib.sha256(new).hexdigest(),
                          "elapsed_seconds":round(time.monotonic()-started,4),
                          "not_git_pack_savings":True},sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("previous",type=Path);p.add_argument("current",type=Path)
    a=p.parse_args();run(a.previous,a.current)
