"""Lossless FSI checkpoint transport. Prior Git commits and receipts are authoritative."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zlib

MIB = 1024 * 1024
FORMAT_MAX_PART_BYTES = 4 * MIB
SHARD_BYTES = FORMAT_MAX_PART_BYTES
SPLIT_AT = 8 * MIB
MAX_BYTES = 128 * MIB
SCHEMA = "fsi.checkpoint.v1"
PART = re.compile(r"checkpoint/part-[0-9]{6}\.bin")
CHUNK = re.compile(r"checkpoint/chunk-[0-9a-f]{64}\.bin")
ANCHOR_AT = 8 * MIB
ANCHOR_MIN = MIB // 4
LAYOUT = "anchored-sha256-v1"
PARTITION_LAYOUT = "canonical-key-buckets-v1"
DELTA_LAYOUT = "base-delta-zlib-v1"
SECTION_MIN = MIB // 8
MAX_PARTS = 512
# Stable canonical JSON ID boundaries; not a parser and never changes bytes.
ANCHOR = re.compile(rb'"00[0-3][0-9a-f]{21}":')

def anchored_chunks(data):
    start = 0
    while start < len(data):
        stop = min(start + SHARD_BYTES, len(data))
        if stop < len(data):
            hit = ANCHOR.search(data, start + ANCHOR_MIN, stop)
            if hit is not None:
                stop = hit.start()
        yield data[start:stop]
        start = stop
RECEIPT = re.compile(r"receipts/[0-9]{4}-[0-9]{2}/[0-9]+-[0-9]+\.json")


def memory_available():
    values = []
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                values.append(int(line.split()[1]) * 1024)
                break
    except (OSError, ValueError):
        pass
    try:
        limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        if limit != "max":
            values.append(max(0, int(limit) - int(Path("/sys/fs/cgroup/memory.current").read_text())))
    except (OSError, ValueError):
        pass
    return min(values) if values else None


def require_capacity(size, directory):
    if type(size) is not int or not 0 < size <= MAX_BYTES:
        raise ValueError("FSI_STATE_CAPACITY: outside bounded logical size")
    free = memory_available()
    if free is None and size > SPLIT_AT:
        raise ValueError("FSI_STATE_CAPACITY: memory headroom unknown")
    if free is not None and free < 12 * size + 256 * MIB:
        raise ValueError("FSI_STATE_CAPACITY: insufficient measured memory")
    if shutil.disk_usage(directory).free < 4 * size + 64 * MIB:
        raise ValueError("FSI_STATE_CAPACITY: insufficient measured disk")


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(MIB), b""):
            h.update(chunk)
    return h.hexdigest()


def descriptor(path):
    return {"bytes": path.stat().st_size, "sha256": digest(path)}


def checked(path, expected):
    if not path.is_file() or path.is_symlink() or descriptor(path) != expected:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: missing or altered file")


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)



def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def key_hash(key):
    return hashlib.sha256(key.encode()).hexdigest()

def partition_chunks(raw):
    """Stable independent sections and hash buckets; only exact canonical input.

    Unknown formats and oversize buckets use the proven fixed-part fallback.
    No logical record is dropped. Bounded by MAX_PARTS and runner headroom.
    """
    try:
        state=json.loads(raw)
        if not isinstance(state,dict) or canonical(state)+b"\n"!=raw:
            return None
        chunks=[]
        def emit(section,kind,bucket,value):
            data=canonical(value)
            if len(data)>SHARD_BYTES or len(chunks)>=MAX_PARTS:
                raise ValueError("partition exceeds capacity")
            chunks.append(({"section":section,"kind":kind,"bucket":bucket},data))
        def split(section,group,prefix):
            if len(canonical(group))<=SHARD_BYTES and prefix:
                emit(section,"map",prefix,group)
                return
            if len(prefix)>=4:
                raise ValueError("partition bucket exceeds capacity")
            children={}
            for key,value in group.items():
                digit=key_hash(key)[len(prefix)]
                children.setdefault(digit,{})[key]=value
            for digit,values in sorted(children.items()):
                split(section,values,prefix+digit)
        for section,value in sorted(state.items()):
            if isinstance(value,dict) and value and len(canonical(value))>SECTION_MIN:
                split(section,value,"")
            else:
                emit(section,"value","",value)
        return chunks or None
    except (ValueError,TypeError,OverflowError,UnicodeError):
        return None

def restore_partition(store,parts,state):
    if not 0<len(parts)<=MAX_PARTS:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: partition count")
    if sum(p["file"]["bytes"] for p in parts)>state["bytes"]+MAX_PARTS*128:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: partition expansion")
    result={};kinds={};seen=set()
    for part in parts:
        section,kind,bucket=part["section"],part["kind"],part["bucket"]
        path=part["path"];info=part["file"]
        if (not isinstance(section,str) or not CHUNK.fullmatch(path)
                or path!=f'checkpoint/chunk-{info["sha256"]}.bin'
                or type(info["bytes"]) is not int or not 0<info["bytes"]<=SHARD_BYTES
                or (section,bucket) in seen or kinds.get(section,kind)!=kind):
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid partition")
        seen.add((section,bucket));kinds[section]=kind
        source=store/path;checked(source,info)
        raw=source.read_bytes();value=json.loads(raw)
        if canonical(value)!=raw:
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: noncanonical partition")
        if kind=="value" and bucket=="" and section not in result:
            result[section]=value
        elif kind=="map" and re.fullmatch(r"[0-9a-f]{1,4}",bucket) and isinstance(value,dict) and value:
            target=result.setdefault(section,{})
            if any(k in target or not key_hash(k).startswith(bucket) for k in value):
                raise ValueError("FSI_CHECKPOINT_INTEGRITY: duplicate or misplaced key")
            target.update(value)
        else:
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid section")
    raw=canonical(result)+b"\n"
    if {"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()}!=state:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: reconstructed state mismatch")
    return raw


def describe_bytes(raw):
    return {"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()}

class DeltaBudgetExceeded(ValueError):
    pass

def semantic_delta(old,new,max_bytes=None):
    ops=[];size=2
    def add(op):
        nonlocal size
        if max_bytes is not None:
            size+=len(canonical(op))+1
            if size>max_bytes:raise DeltaBudgetExceeded("semantic patch budget")
        ops.append(op)
    def walk(a,b,path):
        if isinstance(a,dict) and isinstance(b,dict):
            for k in sorted(a.keys()-b.keys()):add(["d",path+[k]])
            for k in sorted(b):
                if k not in a:add(["s",path+[k],b[k]])
                else:walk(a[k],b[k],path+[k])
        elif canonical(a)!=canonical(b):
            add(["s",path,b])
    walk(old,new,[])
    return ops

def apply_delta(old,ops):
    if not isinstance(ops,list):
        raise ValueError("invalid delta")
    for item in ops:
        if not isinstance(item,list) or len(item) not in (2,3):
            raise ValueError("invalid delta operation")
        op,path,*payload=item
        if not isinstance(path,list) or not path or not all(isinstance(k,str) for k in path):
            raise ValueError("invalid delta path")
        node=old
        for key in path[:-1]:
            if not isinstance(node,dict):
                raise ValueError("invalid delta parent")
            node=node[key]
        if not isinstance(node,dict):
            raise ValueError("invalid delta target")
        if op=="d" and not payload:
            del node[path[-1]]
        elif op=="s" and len(payload)==1:
            node[path[-1]]=payload[0]
        else:
            raise ValueError("invalid delta opcode")
    return old

def inflate_exact(payload,info,maximum=MAX_BYTES):
    n=info["bytes"]
    if type(n) is not int or not 0<n<=maximum:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid compressed length")
    z=zlib.decompressobj()
    raw=z.decompress(payload,n+1)
    if not z.eof or z.unconsumed_tail or z.unused_data or describe_bytes(raw)!=info:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid compressed payload")
    return raw

def delta_payload(store,manifest,kind):
    selected=[p for p in manifest["parts"] if p.get("kind")==kind]
    if not 0<len(selected)<=MAX_PARTS:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: compressed part count")
    sizes=[p["file"]["bytes"] for p in selected]
    if any(type(n) is not int or not 0<n<=FORMAT_MAX_PART_BYTES for n in sizes) or sum(sizes)>MAX_BYTES+MIB:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: compressed transport bound")
    result=[]
    for i,p in enumerate(selected):
        path=p["path"];info=p["file"];n=info["bytes"]
        if (p.get("index")!=i or not CHUNK.fullmatch(path)
                or path!=f'checkpoint/chunk-{info["sha256"]}.bin'
                or type(n) is not int or not 0<n<=FORMAT_MAX_PART_BYTES):
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: compressed part")
        checked(store/path,info);result.append((store/path).read_bytes())
    if sum(map(len,result))>MAX_BYTES+MIB:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: compressed transport bound")
    return b"".join(result)

def restore_delta(store,manifest,directory):
    if not 0<len(manifest["parts"])<=MAX_PARTS or any(p.get("kind") not in ("base","delta") for p in manifest["parts"]):
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: delta inventory")
    require_capacity(max(manifest["base"]["bytes"],manifest["state"]["bytes"],manifest["delta"]["bytes"]),directory)
    base=inflate_exact(delta_payload(store,manifest,"base"),manifest["base"])
    patch=inflate_exact(delta_payload(store,manifest,"delta"),manifest["delta"])
    raw=canonical(apply_delta(json.loads(base),json.loads(patch)))+b"\n"
    if describe_bytes(raw)!=manifest["state"]:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: delta state mismatch")
    return raw

def delta_candidate(store,raw):
    """One compressed immutable base + one cumulative delta. No replay chain.

    Roll the base only if the cumulative delta is substantial; never rewrite
    the historical commit. On a noncanonical or uneconomic state, use fixed
    parts. A prior damaged manifest/base is not silently repaired here.
    """
    new=json.loads(raw)
    if not isinstance(new,dict) or canonical(new)+b"\n"!=raw:
        return None
    prior=store/"checkpoint.json"
    old=json.loads(prior.read_text()) if prior.exists() else None
    base=raw;base_z=None
    if old and old.get("layout")==DELTA_LAYOUT:
        require_capacity(old["base"]["bytes"],store)
        base_z=delta_payload(store,old,"base")
        base=inflate_exact(base_z,old["base"])
    elif (store/"state.json").is_file():
        source=store/"state.json"
        if old:
            checked(source,old["state"])
        require_capacity(source.stat().st_size,store)
        candidate=source.read_bytes()
        if len(candidate)<=MAX_BYTES:
            base=candidate
    parsed=json.loads(base)
    if not isinstance(parsed,dict) or canonical(parsed)+b"\n"!=base:
        base=raw;parsed=new;base_z=None
    try:
        patch=canonical(semantic_delta(parsed,new,max_bytes=len(raw)//2))
    except DeltaBudgetExceeded:
        base=raw;base_z=None;patch=b"[]"
    if canonical(apply_delta(json.loads(base),json.loads(patch)))+b"\n"!=raw:
        return None
    if base_z is None:base_z=zlib.compress(base,6)
    patch_z=zlib.compress(patch,6)
    # A single bounded patch, no unbounded delta-chain startup penalty.
    if len(patch)>len(raw)//2 or len(patch_z)>len(base_z)//4 or len(base)>2*len(raw):
        base=raw;base_z=zlib.compress(raw,6);patch=b"[]";patch_z=zlib.compress(patch,6)
    # Only use if actual compressed active payload materially shrinks.
    if len(base_z)+len(patch_z)>=len(raw)*.75:
        return None
    chunks=[]
    for kind,payload in (("base",base_z),("delta",patch_z)):
        for i,offset in enumerate(range(0,len(payload),SHARD_BYTES)):
            chunks.append(({"kind":kind,"index":i},payload[offset:offset+SHARD_BYTES]))
    if len(chunks)>MAX_PARTS:return None
    return chunks,{"base":describe_bytes(base),"delta":describe_bytes(patch)}

def restore(store, destination):
    store, destination = Path(store), Path(destination)
    index = store / "checkpoint.json"
    if not index.exists():
        if (store / "checkpoint").exists():
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: missing manifest")
        source = store / "state.json"
        require_capacity(source.stat().st_size, destination.parent)
        atomic_bytes(destination, source.read_bytes())
        return "LEGACY_UNSEALED"
    if index.stat().st_size > 256 * 1024:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: oversized manifest")
    manifest = json.loads(index.read_text())
    if manifest.get("schema") != SCHEMA:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid schema")
    state = manifest["state"]
    size = state["bytes"]
    require_capacity(size, destination.parent)
    checked(store / "latest.json", manifest["latest"])
    receipt = manifest.get("receipt")
    if receipt is not None:
        if not RECEIPT.fullmatch(receipt["path"]):
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid receipt path")
        checked(store / receipt["path"], receipt["file"])
    parts = manifest["parts"]
    layout = manifest.get("layout")
    if layout not in (None, LAYOUT, PARTITION_LAYOUT, DELTA_LAYOUT) or (layout and not parts):
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: unknown layout")
    if layout==DELTA_LAYOUT:
        if (store/"state.json").exists():
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: inconsistent delta state")
        atomic_bytes(destination,restore_delta(store,manifest,destination.parent))
    elif layout==PARTITION_LAYOUT:
        if (store/"state.json").exists():
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: inconsistent partition state")
        atomic_bytes(destination,restore_partition(store,parts,state))
    elif not parts:
        source = store / "state.json"
        checked(source, state)
        atomic_bytes(destination, source.read_bytes())
    else:
        if (store / "state.json").exists() or (
            layout is None and len(parts) != (size + SHARD_BYTES - 1) // SHARD_BYTES
        ) or (layout == LAYOUT and (len(parts) > (size + ANCHOR_MIN - 1) // ANCHOR_MIN
                                  or sum(p["file"]["bytes"] for p in parts) != size)):
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: inconsistent parts")
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                for i, item in enumerate(parts):
                    if layout == LAYOUT:
                        path = item["path"]
                        n = item["file"]["bytes"]
                        if (not CHUNK.fullmatch(path) or path != f'checkpoint/chunk-{item["file"]["sha256"]}.bin'
                                or type(n) is not int or not 0 < n <= SHARD_BYTES
                                or (i < len(parts)-1 and n < ANCHOR_MIN)):
                            raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid anchored chunk")
                    else:
                        path = f"checkpoint/part-{i:06d}.bin"
                        if item["path"] != path or item["file"]["bytes"] != min(SHARD_BYTES, size-i*SHARD_BYTES):
                            raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid part")
                    source = store / path
                    checked(source, item["file"])
                    with source.open("rb") as src:
                        shutil.copyfileobj(src, stream, MIB)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                checked(tmp, state)
                os.replace(tmp, destination)
            finally:
                tmp.unlink(missing_ok=True)
    checked(destination, state)
    return "SHA256_VERIFIED"


def pack(source, store, receipt_path=None):
    source, store = Path(source), Path(store)
    require_capacity(source.stat().st_size, store)
    state = descriptor(source)
    parts = []
    layout = None
    changed_bytes = 0
    reused_bytes = 0
    delta_meta={}
    candidate=None
    if state["bytes"]>SPLIT_AT and state["bytes"]>=ANCHOR_AT:
        try:
            candidate=delta_candidate(store,source.read_bytes())
        except (json.JSONDecodeError,UnicodeError):
            # Noncanonical bytes still have a proven fixed transport.
            candidate=None
    if state["bytes"] <= SPLIT_AT:
        atomic_bytes(store / "state.json", source.read_bytes())
        changed_bytes = state["bytes"]
    elif candidate:
        layout = DELTA_LAYOUT
        chunks,delta_meta=candidate
        for location,chunk in chunks:
            sha = hashlib.sha256(chunk).hexdigest()
            name = f"checkpoint/chunk-{sha}.bin"
            target = store / name
            info = {"bytes": len(chunk), "sha256": sha}
            if target.is_file() and not target.is_symlink() and descriptor(target) == info:
                reused_bytes += len(chunk)
            else:
                atomic_bytes(target, chunk)
                changed_bytes += len(chunk)
            parts.append({**location,"path": name, "file": info})
        (store / "state.json").unlink(missing_ok=True)
    else:
        with source.open("rb") as stream:
            i = 0
            while chunk := stream.read(SHARD_BYTES):
                name = f"checkpoint/part-{i:06d}.bin"
                target = store / name
                sha = hashlib.sha256(chunk).hexdigest()
                if not target.is_file() or descriptor(target) != {"bytes":len(chunk),"sha256":sha}:
                    atomic_bytes(target, chunk)
                    changed_bytes += len(chunk)
                else:
                    reused_bytes += len(chunk)
                parts.append({"path": name, "file": descriptor(target)})
                i += 1
        (store / "state.json").unlink(missing_ok=True)
    wanted = {p["path"] for p in parts}
    for path in (store / "checkpoint").glob("*.bin"):
        relative = path.relative_to(store).as_posix()
        if (PART.fullmatch(relative) or CHUNK.fullmatch(relative)) and relative not in wanted:
            path.unlink()  # obsolete active transport only; all prior commits remain
    receipt = None
    if receipt_path:
        if not RECEIPT.fullmatch(receipt_path):
            raise ValueError("invalid receipt path")
        receipt = {"path": receipt_path, "file": descriptor(store / receipt_path)}
    manifest = {"schema":SCHEMA, "state":state, "latest":descriptor(store / "latest.json"),
                "receipt":receipt, "parts":parts}
    if layout:
        manifest["layout"] = layout
    manifest.update(delta_meta)
    atomic_bytes(store / "checkpoint.json", (json.dumps(manifest, sort_keys=True, separators=(",",":"))+"\n").encode())
    with tempfile.TemporaryDirectory(dir=store.parent) as tmp:
        target = Path(tmp) / "state.json"
        if restore(store, target) != "SHA256_VERIFIED":
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: roundtrip unverified")
        checked(target, state)
    print(json.dumps({"checkpoint":"SHA256_VERIFIED","logical_bytes":state["bytes"],"parts":len(parts),
                      "sha256":state["sha256"],"layout":layout or "legacy-fixed",
                      "new_chunk_bytes":changed_bytes,"reused_chunk_bytes":reused_bytes},sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["pack","restore"])
    parser.add_argument("store", type=Path)
    parser.add_argument("state", type=Path)
    parser.add_argument("--receipt")
    args = parser.parse_args()
    if args.mode == "pack":
        pack(args.state,args.store,args.receipt)
    else:
        print(restore(args.store,args.state))


if __name__ == "__main__":
    main()
