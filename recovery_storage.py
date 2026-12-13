"""Lossless bounded receipt store. Legacy receipts remain immutable."""
from pathlib import Path
import gzip,hashlib,json,os,re,shutil,tempfile

MIB=1024**2
GIB=1024**3
SOFT_BYTES=64*MIB
HARD_BYTES=128*MIB
MAX_RAW=1*MIB
MAX_BATCH=16*MIB

def canonical(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def identity(x):
    return hashlib.sha256(canonical(x)).hexdigest()

def inspect(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    total=count=0
    for p in root.rglob("*"):
        if p.is_symlink():raise ValueError("RECOVERY_STORE_SYMLINK")
        if p.is_file():
            total+=p.stat().st_size;count+=1
    disk=shutil.disk_usage(root)
    reserve=max(GIB,disk.total//10)
    room=min(max(0,HARD_BYTES-total),max(0,disk.free-reserve))
    return {"bytes":total,"files":count,"free_bytes":disk.free,"reserve_bytes":reserve,
            "soft_bytes":SOFT_BYTES,"hard_bytes":HARD_BYTES,"write_room_bytes":room,
            "status":"DEFERRED_STORAGE" if room<MAX_BATCH else ("THROTTLED_STORAGE" if total>=SOFT_BYTES else "READY")}

def atomic(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        name=f.name
        try:
            f.write(raw);f.flush();os.fsync(f.fileno())
            f.close();os.replace(name,path)
        finally:
            if os.path.exists(name):os.unlink(name)

def read_receipt(path,expected):
    if path.is_symlink():raise ValueError("RECOVERY_STORE_SYMLINK")
    opener=gzip.open if path.suffix==".gz" else open
    with opener(path,"rb") as f:raw=f.read(MAX_RAW+1)
    if len(raw)>MAX_RAW:raise ValueError("RECOVERY_RECEIPT_OVERSIZE")
    obj=json.loads(raw)
    if identity(obj)!=expected:raise ValueError("RECOVERY_RECEIPT_DIGEST")
    return obj

# Cold manifests are immutable and content-addressed. They are small indexes,
# not a second copy of the experiment payloads.
def cold_members(root):
    import functools
    return _cold_members(str(Path(root).resolve()))

from functools import lru_cache
@lru_cache(maxsize=4)
def _cold_members(root):
    result={}
    for path in sorted((Path(root)/"cold").glob("index-*.json.gz")):
        if path.is_symlink() or path.stat().st_size>MAX_RAW:
            raise ValueError("RECOVERY_COLD_INDEX_SIZE")
        with gzip.open(path,"rb") as f:raw=f.read(MAX_RAW+1)
        if len(raw)>MAX_RAW or hashlib.sha256(raw).hexdigest()!=path.name[6:-8]:
            raise ValueError("RECOVERY_COLD_INDEX_DIGEST")
        obj=json.loads(raw)
        if obj.get("schema")!="recovery-cold.v1" or not re.fullmatch(r"strategy-recovery-archive-[0-9]{4}-[0-9]{2}",obj["tag"]):
            raise ValueError("RECOVERY_COLD_INDEX_SCHEMA")
        if not re.fullmatch(r"[a-f0-9]{64}",obj["archive_sha256"]) or obj["asset"]!="recovery-"+obj["archive_sha256"]+".zip":
            raise ValueError("RECOVERY_COLD_ASSET")
        if type(obj["archive_bytes"]) is not int or not 0<obj["archive_bytes"]<=MAX_BATCH:
            raise ValueError("RECOVERY_COLD_ASSET_SIZE")
        members=obj["members"]
        if not isinstance(members,list) or not 0<len(members)<=128:raise ValueError("RECOVERY_COLD_MEMBER_COUNT")
        for m in members:
            name=m["name"]
            if not re.fullmatch(r"[a-f0-9]{64}-[a-f0-9]{64}\.json\.gz",name) or not re.fullmatch(r"[a-f0-9]{64}",m["file_sha256"]) or type(m["bytes"]) is not int or not 0<m["bytes"]<=MAX_RAW:
                raise ValueError("RECOVERY_COLD_MEMBER")
            old=result.get(name)
            if old and old[1]!=m:raise ValueError("RECOVERY_COLD_DUPLICATE_CONFLICT")
            result.setdefault(name,(obj,m))
    return result

def preserve(root,key,obj):
    if not re.fullmatch(r"[a-f0-9]{64}",key):raise ValueError("RECOVERY_KEY")
    raw=canonical(obj);h=hashlib.sha256(raw).hexdigest()
    if len(raw)>MAX_RAW:raise ValueError("RECOVERY_RECEIPT_OVERSIZE")
    folder=Path(root)/"receipts"
    old=folder/(key+"-"+h+".json")
    new=folder/(key+"-"+h+".json.gz")
    for p in (old,new):
        if p.exists() or p.is_symlink():
            read_receipt(p,h)
            return {"receipt_sha":h,"added_bytes":0,"raw_bytes":len(raw)}
    if new.name in cold_members(root):
        return {"receipt_sha":h,"added_bytes":0,"raw_bytes":len(raw)}
    packed=gzip.compress(raw,compresslevel=6,mtime=0)
    # Check round-trip before durable publication; original evidence is unchanged.
    if gzip.decompress(packed)!=raw:raise ValueError("RECOVERY_ROUNDTRIP")
    if len(packed)>inspect(root)["write_room_bytes"]:raise OSError("RECOVERY_STORAGE_BUDGET")
    atomic(new,packed)
    read_receipt(new,h)
    return {"receipt_sha":h,"added_bytes":len(packed),"raw_bytes":len(raw)}

def write_json(path,obj):
    raw=canonical(obj)+b"\n"
    if len(raw)>MAX_BATCH:raise ValueError("RECOVERY_INDEX_OVERSIZE")
    atomic(Path(path),raw)
