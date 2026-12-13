"""Recovery of immutable archival event receipts. Historical association only."""
import argparse, hashlib, json
import recovery_storage as store
from datetime import datetime,timezone
from pathlib import Path
from fsi import sessions_for,TR
from fsi_engine import INDEX,COSTS,clock,window
from fsi_exit import POLICIES,simulate

VERSION="fsi-archival-recovery-v2"
def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def capability():
    root=Path(__file__).resolve().parent
    return digest({name:hashlib.sha256((root/name).read_bytes()).hexdigest()
                   for name in ("fsi.py","fsi_engine.py","fsi_exit.py","fsi_sources.py","fsi_recovery.py","requirements.txt")})

def inventory(receipt_dir):
    records={}; cap=capability()
    for p in sorted(Path(receipt_dir).rglob("*.json")):
        d=json.loads(p.read_text())
        for e in d.get("archival_events",[]):
            if e.get("status")!="ARCHIVAL_ASSOCIATION_ONLY":continue
            original=digest(e)
            k=digest({"v":VERSION,"capability":cap,"catalog":POLICIES,"original":original})
            records.setdefault(k,{"key":k,"event":e,"original_sha":original,"capability":cap,"receipt":str(p.relative_to(receipt_dir))})
    return records

def replay(ticket,series,sessions):
    e=ticket["event"]
    r={"key":ticket["key"],"id":e["id"],"symbol":e["symbol"],"family":e["family"],"source_time":e["source_time"],
       "receipt":ticket["receipt"],"original_sha":ticket.get("original_sha",digest(e)),"capability":ticket.get("capability"),"research_only":True,"untouched_oos":False,"trade_authorized":False}
    old=next((x.get("outcome") for x in e["marks"] if x["horizon"]==20),None)
    if old is None:return {**r,"status":"BLOCKED_ORIGINAL_ENDPOINT"}
    seen=clock(e["source_time"]).astimezone(TR).date().isoformat()
    ix=next((i for i,x in enumerate(sessions) if x>seen),None)
    if ix is None or ix==0 or seen<sessions[0]:return {**r,"status":"BLOCKED_CALENDAR"}
    rows=series.get(e["symbol"],{});market=series.get(INDEX,{})
    base=window(rows,market,sessions,ix,20)
    if base is None:return {**r,"status":"BLOCKED_COMPLETE_PATH"}
    if any(abs(base[k]-old[k])>.1 for k in ("gross","index")):return {**r,"status":"BLOCKED_REVISED_ENDPOINT","original_endpoint":old,"current_endpoint":base}
    days=sessions[ix:ix+20]
    r["path_sha"]=digest({"days":days,"stock":[rows[d] for d in days],"market":[market[d] for d in days]})
    r["status"]="MEASURED_ARCHIVAL_ASSOCIATION"
    r["original_endpoint"]=old
    r["sides"]={}
    for direction in (1,-1):
        outcomes={}
        for policy in POLICIES:
            # Historical subsequent fundamental observation clocks are not
            # in these receipts: do not substitute empty events as evidence.
            if policy["kind"].startswith("fundamental"):continue
            result=simulate(policy,rows,market,days,direction)
            if result is None:continue
            outcomes[policy["id"]]={**result,"net_by_cost_bps":{str(c):round(result["gross_bps"]-c,3) for c in COSTS},
                "delta_vs_original_bps":round(result["gross_bps"]-direction*old["gross"],3)}
        r["sides"][str(direction)]={"original_net_by_cost_bps":{str(c):direction*old["gross"]-c for c in COSTS},"policies":outcomes}
    r["fundamental_exit_status"]="BLOCKED_SUBSEQUENT_EVENT_CLOCK"
    return r

def select_batch(records,progress,now,limit=96,max_symbols=24):
    """Cold-first bounded replay. Immutable missing original labels cannot
    improve under the same key; changed original receipt gets a new key."""
    epoch=int(now.timestamp())
    permanent={"MEASURED_ARCHIVAL_ASSOCIATION","BLOCKED_ORIGINAL_ENDPOINT"}
    keys=[k for k in records if progress.get(k,{}).get("status") not in permanent
          and (not progress.get(k) or epoch-progress[k].get("checked_ts",0)>=min(30,2**min(5,max(0,progress[k].get("attempts",1)-1)))*86400)]
    keys.sort(key=lambda k:(progress.get(k,{}).get("attempts",0),records[k]["event"]["source_time"],k))
    symbols=set();batch=[]
    for k in keys:
        sym=records[k]["event"]["symbol"]
        if sym not in symbols and len(symbols)>=max_symbols:continue
        symbols.add(sym);batch.append(records[k])
        if len(batch)>=limit:break
    return batch

def run(receipt_dir,state_dir,loader,now,limit=96):
    state_dir=Path(state_dir);state_dir.mkdir(parents=True,exist_ok=True)
    state_file=state_dir/"progress.json"
    progress=json.loads(state_file.read_text()) if state_file.exists() else {}
    records=inventory(receipt_dir)
    capacity=store.inspect(state_dir)
    batch=[] if capacity["status"]=="DEFERRED_STORAGE" else select_batch(records,progress,now,min(limit,24) if capacity["status"]=="THROTTLED_STORAGE" else limit)
    sessions=sessions_for(now,now.date().isoformat())
    series=loader(sorted({x["event"]["symbol"] for x in batch}|{INDEX})) if batch else {}
    results=[];added=raw=0
    for ticket in batch:
        r=replay(ticket,series,sessions);k=r["key"];results.append(r)
        receipt=store.preserve(state_dir,k,r)
        if receipt["receipt_sha"]!=digest(r):raise ValueError("RECOVERY_DIGEST_CONTRACT")
        added+=receipt["added_bytes"];raw+=receipt["raw_bytes"]
        progress[k]={"status":r["status"],"attempts":progress.get(k,{}).get("attempts",0)+1,"receipt_sha":digest(r),"checked_ts":int(now.timestamp())}
    if capacity["status"]!="DEFERRED_STORAGE":store.write_json(state_file,progress)
    storage={**capacity,"added_compressed_bytes":added,"raw_receipt_bytes":raw}
    print("RECOVERY_STORAGE",json.dumps(storage,sort_keys=True))
    return {"schema":VERSION,"inventory":len(records),"measured_total":sum(progress.get(k,{}).get("status")=="MEASURED_ARCHIVAL_ASSOCIATION" for k in records),"measured_all_versions":sum(v["status"]=="MEASURED_ARCHIVAL_ASSOCIATION" for v in progress.values()),"results":results,"storage":storage}

def main():
    p=argparse.ArgumentParser();p.add_argument("--receipts",required=True);p.add_argument("--state",required=True);p.add_argument("--output",required=True);a=p.parse_args()
    from fsi_sources import daily
    r=run(a.receipts,a.state,daily,datetime.now(timezone.utc))
    Path(a.output).write_text(json.dumps(r,allow_nan=False,indent=2)+"\n")
    print(json.dumps({"inventory":r["inventory"],"measured_total":r["measured_total"],"measured_all_versions":r["measured_all_versions"],"batch":[[x["id"],x["status"]] for x in r["results"]]}))
if __name__=="__main__":main()
