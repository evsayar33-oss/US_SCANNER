"""Daily exchange directory snapshot; no current-list backfill is claimed point-in-time."""
import csv,io,re
from urllib.request import Request,urlopen
from datetime import datetime,timezone
from pathlib import Path

BASE="https://www.nasdaqtrader.com/dynamic/SymDir/"
EXCLUDED=re.compile(r"\b(warrants?|rights?|units?|preferred|preference|notes?|debentures?|bonds?|fund|trust preferred|acquisition rights|depositary shares)\b",re.I)

def parse(text,kind):
    out={}
    for r in csv.DictReader(io.StringIO(text),delimiter="|"):
        sym=r.get("Symbol") if kind=="nasdaq" else r.get("ACT Symbol")
        name=r.get("Security Name") or ""
        if not sym or not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}",sym):continue
        if r.get("Test Issue")!="N" or r.get("ETF")!="N" or r.get("NextShares")=="Y":continue
        if kind=="other" and r.get("Exchange") not in ("N","A"):continue
        if EXCLUDED.search(name):continue
        sym=sym.replace(".","-")
        out[sym]={"name":name[:180],"exchange":"NASDAQ" if kind=="nasdaq" else ("NYSE" if r["Exchange"]=="N" else "NYSE_AMERICAN")}
    return out

def download(url):
    with urlopen(Request(url,headers={"User-Agent":"US Scanner research/1.0"}),timeout=20) as r:
        raw=r.read(8_000_001)
    if len(raw)>8_000_000:raise ValueError("directory capacity")
    return raw.decode("utf-8-sig")

def refresh(state,now,loader=download):
    today=now.date().isoformat(); old=state.get("universe",{})
    if old and state.get("universe_date")==today:return old,"CURRENT_DIRECTORY_CACHE"
    try:
        a=parse(loader(BASE+"nasdaqlisted.txt"),"nasdaq"); b=parse(loader(BASE+"otherlisted.txt"),"other")
        if len(a)<1000 or len(b)<500:raise ValueError("incomplete exchange directory")
        combined={**a,**b}
        # preserve the original fixed cohort ring for backfill, keep changes separately
        prior=set(old); cur=set(combined)
        state["universe_changes"]={"added":sorted(cur-prior),"removed":sorted(prior-cur),"observed_date":today}
        from universe_observations import record
        try:
            state["exchange_directory_observation_status"]=record(
                state.setdefault("exchange_directory_observations",{}),today,
                [s+":"+v["exchange"] for s,v in combined.items()])
        except ValueError:
            state["exchange_directory_observation_status"]="OBSERVATION_REJECTED"
        state["universe"]=combined;state["universe_date"]=today
        return combined,"DIRECTORY_READY"
    except Exception:
        if old:return old,"STALE_DIRECTORY_CACHE"
    # Clearly identified seed; not presented as full coverage.
    seed=Path(__file__).with_name("universe_seed.txt").read_text().split()
    return {s:{"name":"","exchange":"UNVERIFIED_SEED"} for s in seed},"SEED_ONLY_DIRECTORY_UNAVAILABLE"
