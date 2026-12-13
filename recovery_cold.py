"""Seal newly generated recovery receipts into verified immutable release bundles.

Only untracked (new) hot copies can be removed, after remote readback and index
publication. Old tracked evidence and all native strategy state stay untouched.
"""
import argparse,gzip,hashlib,json,os,re,shutil,subprocess,tempfile,zipfile
from datetime import datetime,timezone
from pathlib import Path
import recovery_storage as S

def file_sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def members(root,worktree):
    root,worktree=Path(root).resolve(),Path(worktree).resolve()
    rel=(root/"receipts").relative_to(worktree)
    raw=subprocess.check_output(["git","-C",str(worktree),"ls-files","-z","--others","--exclude-standard","--",str(rel)],timeout=30)
    paths=[]
    for item in raw.split(b"\0"):
        if not item:continue
        p=worktree/os.fsdecode(item)
        if p.parent!=root/"receipts" or not re.fullmatch(r"[a-f0-9]{64}-[a-f0-9]{64}\.json\.gz",p.name):
            raise ValueError("RECOVERY_UNEXPECTED_NEW_FILE")
        if p.is_symlink() or not p.is_file():raise ValueError("RECOVERY_UNSAFE_NEW_FILE")
        paths.append(p)
    return sorted(paths)

def build(paths,root):
    rows=[];total=0
    if not 0<len(paths)<=128:raise ValueError("RECOVERY_COLD_BATCH_COUNT")
    target=root/"pack.zip"
    with zipfile.ZipFile(target,"x",compression=zipfile.ZIP_STORED) as z:
        for p in paths:
            digest=p.name.split("-")[-1].removesuffix(".json.gz")
            S.read_receipt(p,digest)
            size=p.stat().st_size;total+=size
            if not 0<size<=S.MAX_RAW or total>S.MAX_BATCH-1024*1024:raise ValueError("RECOVERY_COLD_BATCH_SIZE")
            info=zipfile.ZipInfo(p.name,(1980,1,1,0,0,0));info.compress_type=zipfile.ZIP_STORED
            data=p.read_bytes()
            z.writestr(info,data)
            rows.append({"name":p.name,"bytes":len(data),"file_sha256":hashlib.sha256(data).hexdigest()})
    sha=file_sha(target);target=target.rename(root/("recovery-"+sha+".zip"))
    if target.stat().st_size>S.MAX_BATCH:raise ValueError("RECOVERY_COLD_PACK_SIZE")
    return target,{"schema":"recovery-cold.v1","asset":target.name,"archive_sha256":sha,"archive_bytes":target.stat().st_size,"members":rows}

def verify(pack,manifest):
    if pack.stat().st_size!=manifest["archive_bytes"] or file_sha(pack)!=manifest["archive_sha256"]:
        raise ValueError("RECOVERY_COLD_ARCHIVE_DIGEST")
    rows=manifest["members"]
    with zipfile.ZipFile(pack) as z:
        if z.namelist()!=[x["name"] for x in rows]:raise ValueError("RECOVERY_COLD_MEMBER_LIST")
        for info,m in zip(z.infolist(),rows):
            if info.compress_type!=zipfile.ZIP_STORED or info.file_size!=m["bytes"] or info.compress_size!=info.file_size or not 0<info.file_size<=S.MAX_RAW:
                raise ValueError("RECOVERY_COLD_MEMBER_SIZE")
            if hashlib.sha256(z.read(info)).hexdigest()!=m["file_sha256"]:
                raise ValueError("RECOVERY_COLD_MEMBER_DIGEST")
    return True

def gh(args,check=True):
    return subprocess.run(["gh",*args],check=check,capture_output=True,text=True,timeout=120)

class Release:
    def __init__(self,repo):self.repo=repo
    def publish(self,tag,pack,manifest,tmp):
        endpoint=f"repos/{self.repo}/releases/tags/{tag}"
        r=gh(["api",endpoint],check=False)
        if r.returncode:
            if "HTTP 404" not in r.stderr:raise RuntimeError("RECOVERY_COLD_RELEASE_LOOKUP")
            gh(["release","create",tag,"-R",self.repo,"--target",os.environ["GITHUB_SHA"],"--latest=false",
                "--title","Immutable strategy recovery receipts "+tag[-7:],"--notes","Content-addressed recovery evidence. Do not overwrite or delete."])
            r=gh(["api",endpoint])
        release=json.loads(r.stdout)
        assets=[]
        for page in range(1,11):
            a=json.loads(gh(["api",f"repos/{self.repo}/releases/{release['id']}/assets?per_page=100&page={page}"]).stdout)
            assets.extend(a)
            if len(a)<100:break
        else:raise ValueError("RECOVERY_COLD_RELEASE_ASSET_BOUND")
        old=next((x for x in assets if x["name"]==pack.name),None)
        if old is None:
            if len(assets)>=900:raise ValueError("RECOVERY_COLD_RELEASE_NEEDS_SHARD")
            gh(["release","upload",tag,str(pack),"-R",self.repo])
        elif old.get("size")!=manifest["archive_bytes"]:raise ValueError("RECOVERY_COLD_EXISTING_ASSET")
        verify_dir=tmp/"download";verify_dir.mkdir()
        gh(["release","download",tag,"--pattern",pack.name,"-R",self.repo,"--dir",str(verify_dir)])
        return verify_dir/pack.name

def seal(root,paths,remote,*,dry_run=False,tag=None):
    root=Path(root).resolve();paths=list(paths)
    if not paths:return {"status":"NO_NEW_RECEIPTS","sealed":0}
    if any(p.resolve().parent!=root/"receipts" for p in paths):raise ValueError("RECOVERY_COLD_SOURCE_PATH")
    tag=tag or "strategy-recovery-archive-"+datetime.now(timezone.utc).strftime("%Y-%m")
    if not re.fullmatch(r"strategy-recovery-archive-[0-9]{4}-[0-9]{2}",tag):raise ValueError("RECOVERY_COLD_TAG")
    disk=shutil.disk_usage(root)
    if disk.free-max(S.GIB,disk.total//10)<3*S.MAX_BATCH:raise OSError("RECOVERY_COLD_DISK")
    with tempfile.TemporaryDirectory(prefix="recovery-cold-",dir=root) as d:
        tmp=Path(d);pack,manifest=build(paths,tmp);manifest["tag"]=tag
        verify(pack,manifest)
        result={"status":"LOCAL_VERIFIED" if dry_run else "REMOTE_VERIFIED","sealed":len(paths),
                "archive_bytes":manifest["archive_bytes"],"archive_sha256":manifest["archive_sha256"]}
        if dry_run:return result
        readback=remote.publish(tag,pack,manifest,tmp)
        verify(readback,manifest)
        payload=S.canonical(manifest);h=hashlib.sha256(payload).hexdigest()
        index=root/"cold"/("index-"+h+".json.gz")
        packed=gzip.compress(payload,compresslevel=6,mtime=0)
        if index.exists() and index.read_bytes()!=packed:raise ValueError("RECOVERY_COLD_INDEX_COLLISION")
        if not index.exists():S.atomic(index,packed)
        S._cold_members.cache_clear()
        known=S.cold_members(root)
        for p,m in zip(paths,manifest["members"]):
            if file_sha(p)!=m["file_sha256"] or p.name not in known:raise ValueError("RECOVERY_COLD_SOURCE_CHANGED")
        # Only disposable new hot copies. Authoritative verified release and
        # immutable index are already present; original Git records are untouched.
        for p in paths:p.unlink()
        return result

def restore(root,name,destination,repo):
    obj,m=S.cold_members(root)[name]
    dest=Path(destination)
    if dest.exists():raise FileExistsError(dest)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        tmp=Path(tmp)
        gh(["release","download",obj["tag"],"--pattern",obj["asset"],"-R",repo,"--dir",str(tmp)])
        pack=tmp/obj["asset"];verify(pack,obj)
        with zipfile.ZipFile(pack) as z:data=z.read(name)
        p=tmp/name;p.write_bytes(data)
        S.read_receipt(p,name.split("-")[-1].removesuffix(".json.gz"))
        os.link(p,dest)
    return dest

def main():
    p=argparse.ArgumentParser();p.add_argument("--state",type=Path,required=True);p.add_argument("--worktree",type=Path,required=True)
    p.add_argument("--dry-run",action="store_true");a=p.parse_args()
    paths=members(a.state,a.worktree)
    result=seal(a.state,paths,Release(os.environ["GITHUB_REPOSITORY"]),dry_run=a.dry_run)
    print("RECOVERY_COLD "+json.dumps(result,sort_keys=True),flush=True)
if __name__=="__main__":main()
