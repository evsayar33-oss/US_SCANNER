"""Read-only, hash-verified fundamental hypothesis transfer; no upstream PnL or orders."""
import base64
import hashlib
import json
import math
import re
import os
import subprocess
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

def raw_bytes(url,limit):
    with urlopen(Request(url,headers={"User-Agent":"FSI-pinned-peer/1"}),timeout=12) as response:
        raw=response.read(limit+1)
    if not raw or len(raw)>limit:raise ValueError("peer raw capacity")
    return raw

def pinned_raw(peer, *, raw_reader=raw_bytes, runner=subprocess.run):
    """Independent Git ref transport, then content pinned raw read.
    
    No access token, external code execution, or mutable branch raw fallback.
    The same commit's checkpoint must attest the exact public report bytes.
    """
    if peer not in PEERS:raise ValueError("unknown peer")
    env={**os.environ,"GIT_TERMINAL_PROMPT":"0","GIT_CONFIG_NOSYSTEM":"1"}
    result=runner(["git","-c","credential.helper=","ls-remote","--refs",
                  "https://github.com/evsayar33-oss/"+peer+".git","refs/heads/fsi-state"],
                  check=True,capture_output=True,text=True,timeout=15,env=env)
    rows=result.stdout.splitlines()
    if len(rows)!=1:raise ValueError("peer ref ambiguity")
    pin,ref=rows[0].split("\t")
    if ref!="refs/heads/fsi-state" or not re.fullmatch(r"[a-f0-9]{40}",pin):raise ValueError("peer commit pin")
    base="https://raw.githubusercontent.com/evsayar33-oss/"+peer+"/"+pin+"/"
    raw=raw_reader(base+"latest.json",MAX_BYTES)
    cp=json.loads(raw_reader(base+"checkpoint.json",MAX_BYTES))
    size=len(raw)
    if (cp.get("schema")!="fsi.checkpoint.v1" or cp.get("latest")!={"bytes":size,"sha256":hashlib.sha256(raw).hexdigest()}):
        raise ValueError("peer checkpoint byte identity")
    return {"size":size,"path":"latest.json","encoding":"base64",
            "sha":hashlib.sha1(f"blob {size}\0".encode()+raw).hexdigest(),
            "content":base64.b64encode(raw).decode(),"commit_pin":pin}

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

def collect(peer,now,reader=None):
    if peer not in PEERS:raise ValueError("unknown peer")
    status={"peer":peer,"status":"UNAVAILABLE","research_only":True,"trade_authorized":False}
    try:
        url="https://api.github.com/repos/evsayar33-oss/"+peer+"/contents/latest.json?ref=fsi-state"
        transport="GITHUB_CONTENTS_API"
        if reader is not None:
            doc=reader(url)
        else:
            try:
                doc=read(url)
            except (OSError,ValueError,TypeError,KeyError):
                doc=pinned_raw(peer)
                transport="GIT_PINNED_RAW_CHECKPOINT"
        status["transport"]=transport
        if transport=="GIT_PINNED_RAW_CHECKPOINT":status["commit_pin"]=doc["commit_pin"]
        size=doc["size"];pin=doc["sha"]
        if (type(size) is not int or not 0<size<=MAX_BYTES or not isinstance(pin,str)
                or not re.fullmatch(r"[a-f0-9]{40}",pin) or doc.get("path")!="latest.json"
                or doc.get("encoding")!="base64"):raise ValueError("peer locator")
        encoded="".join(doc["content"].split())
        if len(encoded)>4*((MAX_BYTES+2)//3):raise ValueError("peer capacity")
        raw=base64.b64decode(encoded,validate=True)
        if len(raw)!=size or hashlib.sha1(f"blob {size}\0".encode()+raw).hexdigest()!=pin:
            raise ValueError("peer blob mismatch")
        report=json.loads(raw);study=report["discovery"]
        observed=datetime.fromisoformat(report["asof"].replace("Z","+00:00"))
        if (report.get("schema")!=PEERS[peer] or report.get("research_only") is not True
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
                    or any(type(results.get(k)) is not int or results[k]<v for k,v in (("distinct_days",20),("distinct_issuers",8)))
                    or (verdict=="NO_PASS")!=(uplift<=0)):continue
            r=safe_recipe(row.get("recipe"))
            if not r or row.get("peer_lineage") or "transfer" in row or row.get("recipe",{}).get("origin")=="peer_development":continue
            source_id=r["id"]
            if verdict=="NO_PASS":
                r=d.mutation(r,"reverse","peer_development")
            else:r={**r,"origin":"peer_development"}
            if not r:continue
            candidates.append({"recipe":r,"proof":{"peer":peer,"blob_sha":pin,"observed_at":observed.isoformat(),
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
            if not r or row.get("peer_lineage") or "transfer" in row or row["recipe"].get("origin")=="peer_development":continue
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
        observed_count=len(candidates)-matured_count
        feedback=study.get("peer_feedback_frontier",[])
        if not isinstance(feedback,list) or len(feedback)>12:raise ValueError("peer feedback bound")
        feedback_count=0
        local_peer=next(k for k in PEERS if k!=peer)
        for row in feedback:
            if not isinstance(row,dict) or row.get("source_peer")!=local_peer or row.get("research_only") is not True or row.get("trade_authorized") is not False:continue
            source_rule=row.get("source_rule")
            if not isinstance(source_rule,str) or not re.fullmatch(r"[a-f0-9]{24}",source_rule):continue
            results=row.get("development_results",{})
            if not isinstance(results,dict):continue
            verdict=results.get("status");uplift=results.get("shock_rate_uplift")
            if (verdict not in ("NO_PASS","POSITIVE_EXPLORATORY") or type(uplift) not in (int,float)
                    or not math.isfinite(uplift) or (verdict=="NO_PASS")!=(uplift<=0)
                    or any(type(results.get(k)) is not int or results[k]<v for k,v in
                           (("paired_windows",30),("distinct_days",20),("distinct_issuers",8)))):continue
            r=safe_recipe(row.get("recipe"))
            if not r:continue
            # One further local test family, never import a return or overwrite
            # the original trial. Descendants cannot echo feedback indefinitely.
            kind="reverse" if verdict=="NO_PASS" else "horizon"
            child=d.mutation(r,kind,"peer_development")
            if not child or child["id"] in existing:continue
            existing.add(child["id"]);feedback_count+=1
            candidates.append({"recipe":child,"proof":{"peer":peer,"blob_sha":pin,
                "observed_at":observed.isoformat(),"source_rule":source_rule,"source_feedback_rule":r["id"],
                "transform":"feedback_"+kind,"source_outcome_evaluated":True,"research_only":True,"trade_authorized":False}})
        receipt_id=hashlib.sha256(json.dumps([peer,"fsi-state","latest.json",pin],separators=(",",":")).encode()).hexdigest()
        for item in candidates:
            item["proof"].update(source_receipt_id=receipt_id, source_transport=transport,
                proposed_template_id=item["recipe"]["id"], template_namespace=d.VERSION,
                source_market=PEERS[peer], local_market=PEERS[local_peer],
                independent_validation=False)
        return candidates,{**status,"status":"SOURCE_VERIFIED","blob_sha":pin,"source_receipt_id":receipt_id,"observed_at":observed.isoformat(),
                           "eligible_recent":matured_count,"observed_design_challengers":observed_count,
                           "feedback_challengers":feedback_count}
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,subprocess.SubprocessError) as exc:
        return [],{**status,"reason":type(exc).__name__}
