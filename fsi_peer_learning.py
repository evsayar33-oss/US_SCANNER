"""Read-only, hash-verified fundamental hypothesis transfer; no upstream PnL or orders."""
import base64
import hashlib
import json
import math
import re
from datetime import datetime,timedelta
from urllib.request import Request,urlopen
import fsi_discovery as d

PEERS={"bist_scanner":"FSI_BIST_1","US_SCANNER":"FSI_US_1"}
MAX_BYTES=512*1024

def read(url):
    with urlopen(Request(url,headers={"User-Agent":"FSI-research-peer/1","Accept":"application/vnd.github+json"}),timeout=8) as response:
        raw=response.read(2*MAX_BYTES+1)
    if len(raw)>2*MAX_BYTES:raise ValueError("peer envelope too large")
    return json.loads(raw)

def safe_recipe(r):
    if not isinstance(r,dict) or set(r)-{"lane","family","tier","conditions","mode","horizon","direction","id","origin","parent"}:
        return None
    if (r.get("lane")!="event" or r.get("family") not in d.EVENT_FAMILIES or r.get("tier") not in d.TIERS
            or r.get("mode") not in d.MODES or type(r.get("horizon")) is not int or r["horizon"] not in d.HORIZONS
            or type(r.get("direction")) is not int or r["direction"] not in (-1,1)):
        return None
    conditions=r.get("conditions")
    if not isinstance(conditions,list) or len(conditions)>4:return None
    if len(conditions)<=1 and r["mode"]!="all":return None
    seen=set()
    for c in conditions:
        if not isinstance(c,dict) or set(c)!={"feature","method","threshold"}:return None
        name=c["feature"];t=c["threshold"]
        if not isinstance(name,str) or name not in d.THRESHOLDS or name in seen or c["method"] not in d.methods(name):
            return None
        if type(t) not in (int,float) or not math.isfinite(t) or not min(d.THRESHOLDS[name])/4<=t<=max(d.THRESHOLDS[name])*4:
            return None
        seen.add(name)
    if r.get("id")!=d.recipe_id(r):return None
    return {k:v for k,v in r.items() if k not in ("parent","origin")}

def verified_blob(doc,path,limit=MAX_BYTES):
    size=doc["size"];pin=doc["sha"]
    if (type(size) is not int or not 0<size<=limit or not isinstance(pin,str)
            or not re.fullmatch(r"[a-f0-9]{40}",pin) or doc.get("path")!=path
            or doc.get("encoding")!="base64"):raise ValueError("peer locator")
    encoded="".join(doc["content"].split())
    if len(encoded)>4*((limit+2)//3):raise ValueError("peer capacity")
    raw=base64.b64decode(encoded,validate=True)
    if len(raw)!=size or hashlib.sha1(f"blob {size}\0".encode()+raw).hexdigest()!=pin:
        raise ValueError("peer blob mismatch")
    return raw,pin

def collect(peer,now,reader=read):
    if peer not in PEERS:raise ValueError("unknown peer")
    status={"peer":peer,"status":"UNAVAILABLE","research_only":True,"trade_authorized":False}
    try:
        base="https://api.github.com/repos/evsayar33-oss/"+peer
        commit=reader(base+"/git/ref/heads/fsi-state")["object"]["sha"]
        if not isinstance(commit,str) or not re.fullmatch(r"[a-f0-9]{40}",commit):
            raise ValueError("peer state commit")
        raw,pin=verified_blob(reader(base+"/contents/latest.json?ref="+commit),"latest.json")
        cpraw,cp_pin=verified_blob(reader(base+"/contents/checkpoint.json?ref="+commit),"checkpoint.json")
        checkpoint=json.loads(cpraw)
        summary_sha=hashlib.sha256(raw).hexdigest()
        if (checkpoint.get("schema")!="fsi.checkpoint.v1"
                or checkpoint.get("latest")!={"bytes":len(raw),"sha256":summary_sha}):
            raise ValueError("peer checkpoint summary mismatch")
        report=json.loads(raw);study=report["discovery"]
        observed=datetime.fromisoformat(report["asof"].replace("Z","+00:00"))
        if (report.get("schema")!=PEERS[peer] or report.get("research_scope")!="FUNDAMENTAL_ONLY" or report.get("research_only") is not True
                or report.get("trade_authorized") is not False or observed.tzinfo is None
                or not timedelta(0)<=now-observed<=timedelta(days=7)
                or study.get("version")!=d.VERSION or study.get("research_scope")!="FUNDAMENTAL_ONLY"
                or study.get("trade_authorized") is not False):
            raise ValueError("peer contract or clock")
        recent=study["recent"]
        if not isinstance(recent,list) or len(recent)>24:raise ValueError("peer bounded recent")
        candidates=[]
        for row in recent:
            if not isinstance(row,dict):continue
            results=row.get("development_results",{})
            if not isinstance(results,dict):continue
            verdict=results.get("status");paired=results.get("paired_windows")
            uplift=results.get("shock_rate_uplift")
            if (verdict not in ("NO_PASS","POSITIVE_EXPLORATORY") or type(paired) is not int or paired<30
                    or type(uplift) not in (int,float) or not math.isfinite(uplift)
                    or (verdict=="NO_PASS")!=(uplift<=0)):continue
            r=safe_recipe(row.get("recipe"))
            if not r or "transfer" in row or row.get("recipe",{}).get("origin")=="peer_development":continue
            source_id=r["id"]
            if verdict=="NO_PASS":
                r=d.mutation(r,"reverse","peer_development")
            else:r={**r,"origin":"peer_development"}
            if not r:continue
            candidates.append({"recipe":r,"proof":{"peer":peer,"blob_sha":pin,"state_commit":commit,"summary_sha256":summary_sha,"checkpoint_blob_sha":cp_pin,"observed_at":observed.isoformat(),
                "source_rule":source_id,"transform":"reverse_failure" if verdict=="NO_PASS" else "retest_positive",
                "research_only":True,"trade_authorized":False}})
        # Outcome-qualified transfers retain priority. Observed active rules
        # can seed a separate design-only challenger without waiting 45 cycles.
        # The local engine still starts at zero matches and collects its own
        # outcomes; no positive/negative result is inferred from match counts.
        matured_count=len(candidates)
        frontier=study.get("observed_peer_designs",[])
        if not isinstance(frontier,list) or len(frontier)>12:
            raise ValueError("peer observed frontier bound")
        existing={v["recipe"]["id"] for v in candidates}
        for row in frontier:
            if not isinstance(row,dict):continue
            n=row.get("observed_matches")
            if (row.get("status")!="OBSERVED_DESIGN_OUTCOME_NOT_EVALUATED"
                    or row.get("research_only") is not True or row.get("trade_authorized") is not False
                    or type(n) is not int or n<=0):continue
            r=safe_recipe(row.get("recipe"))
            if not r or row["recipe"].get("origin")=="peer_development":continue
            source_id=r["id"]
            # Generate both local challenger forms, not an outcome-based reversal.
            # The normal bounded local admission queue deduplicates all IDs.
            for kind in ("horizon","add"):
                child=d.mutation(r,kind,"peer_development")
                if not child or child["id"] in existing:continue
                existing.add(child["id"])
                candidates.append({"recipe":child,"proof":{"peer":peer,"blob_sha":pin,
                    "observed_at":observed.isoformat(),"source_rule":source_id,
                    "transform":"observed_design_"+kind,"source_outcome_evaluated":False,
                    "source_observed_matches":n,"research_only":True,"trade_authorized":False}})
        return candidates,{**status,"status":"SOURCE_VERIFIED","blob_sha":pin,"state_commit":commit,"summary_sha256":summary_sha,"checkpoint_blob_sha":cp_pin,"observed_at":observed.isoformat(),
                           "eligible_recent":matured_count,"observed_design_challengers":len(candidates)-matured_count}
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
        return [],{**status,"reason":type(exc).__name__}
