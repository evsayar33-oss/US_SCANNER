"""General market rules: no ticker-specific optimization, no trade authorization."""
from datetime import date, datetime, timezone
from hashlib import sha256
from itertools import product
from statistics import median, mean
import math
import json

VERSION = "FSI_US_1"
INDEX = "IWM"
HORIZONS = (1, 3, 5, 10, 20)
COSTS = (35, 70, 150)
FAMILIES = ("financial", "contract", "ownership", "regulatory", "valuation", "macro", "liquidity", "technical", "attention", "other")

FUNDAMENTAL_FAMILIES=("financial","contract","ownership","regulatory","valuation","macro")
FUNDAMENTAL_TIERS=("authorized_disclosure","reported_snapshot","news_lead")
def is_fundamental_event(e):
    return e.get("family") in FUNDAMENTAL_FAMILIES and e.get("tier") in FUNDAMENTAL_TIERS

def retire_legacy_pending(state):
    # Preserve old instruments and outcomes permanently, but never settle them
    # into the new fundamental-only evidence namespace.
    retired=state.setdefault("retired_pending",{})
    for eid,p in list(state.get("pending",{}).items()):
        if not p.get("fundamental_scope"):
            retired.setdefault(eid,p)
            del state["pending"][eid]


def key(*parts):
    return sha256(json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]

def clock(s):
    t = datetime.fromisoformat(s) if isinstance(s, str) else s
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError("missing timezone")
    return t.astimezone(timezone.utc)

def finite(x):
    return type(x) in (float, int) and math.isfinite(x)

def valid(r):
    return r is not None and len(r)==5 and all(finite(x) for x in r) and 0<r[2]<=min(r[0],r[3])<=max(r[0],r[3])<=r[1] and r[4]>=0

def relative(a,b):
    return (a-b)/abs(b) if finite(a) and finite(b) and b!=0 else None

def materiality(a,b):
    return abs(a/b) if finite(a) and finite(b) and b>0 else None

ISSUER_GROUPS={}
def issuer_key(sym):
    return ISSUER_GROUPS.get(sym,sym)

def cohort(sym):
    return "issuer_holdout" if int(key("issuer",issuer_key(sym)),16)%5==0 else "development"

def features(rows, market, sessions, i):
    if i<61:return None
    d,p=sessions[i],sessions[i-1]
    a,b,c,e=rows.get(p),rows.get(d),market.get(p),market.get(d)
    if not all(valid(r) for r in (a,b,c,e)) or b[4]<=0:return None
    history=sessions[i-60:i]
    good=[rows[x] for x in history if valid(rows.get(x))]
    if len(good)<48:return None
    base=median(r[3]*r[4] for r in good)
    if base<=0:return None
    residuals=[]; illiq=[]
    for x,y in zip(sessions[i-61:i-1],history):
        u,v,m,n=rows.get(x),rows.get(y),market.get(x),market.get(y)
        if all(valid(r) for r in (u,v,m,n)) and v[4]>0:
            residuals.append(v[3]/u[3]-n[3]/m[3])
            illiq.append(abs(v[3]/u[3]-1)/(v[3]*v[4])*1e6)
    if len(residuals)<40:return None
    center=median(residuals); mad=median(abs(x-center) for x in residuals)
    excess=b[3]/a[3]-e[3]/c[3]
    return {"turnover":base,"amihud":median(illiq),"zero_fraction":sum(r[4]==0 for r in good)/len(good),
            "excess":excess,"z":(excess-center)/max(1.4826*mad,.005),
            "turnover_ratio":b[3]*b[4]/base,"gap":b[0]/a[3]-1}

def shock(f):
    return abs(f["excess"])>=.04 and abs(f["z"])>=3

def rules():
    return [dict(kind=k, threshold=t, horizon=h, direction=d) for k,t,h,d in product(
        ("price_shock","turnover","quiet_pressure"),(2,3),HORIZONS,(1,-1))]

def matches(r,f):
    d,t=r["direction"],r["threshold"]
    if r["kind"]=="price_shock":return d*f["z"]>=t and d*f["excess"]>=.03
    if r["kind"]=="turnover":return f["turnover_ratio"]>=t and d*f["excess"]>0
    return f["turnover_ratio"]>=t and 0<d*f["excess"]<.025

def window(rows,market,sessions,i,h):
    if i<0 or i+h>len(sessions):return None
    ds=sessions[i:i+h]
    if not all(valid(rows.get(d)) and valid(market.get(d)) and rows[d][4]>0 for d in ds):return None
    a,b=rows[ds[0]],rows[ds[-1]]; c,e=market[ds[0]],market[ds[-1]]
    return {"gross":10000*(b[3]/a[0]-1),"index":10000*(e[3]/c[0]-1)}

def add(stats,name,split,sym,day,result,direction=1):
    item=stats.setdefault(name,{}).setdefault(split,{"days":{},"issuers":{},"missing":0})
    if result is None:item["missing"]+=1;return
    raw=direction*result["gross"]; ex=direction*(result["gross"]-result["index"])
    row=item["days"].setdefault(day,[0,0.,0.])
    row[0]+=1;row[1]=round(row[1]+raw,3);row[2]=round(row[2]+ex,3)
    group=issuer_key(sym)
    item["issuers"][group]=item["issuers"].get(group,0)+1

def summary(item,split="development",control=False):
    from fsi_validation import stats
    return stats(item,split,control=control)

def historical_scan(sym,rows,market,sessions,start,end,split_date,stats,liquidity_cutoffs=None,measure_rules=True):
    counts={"valid_days":0,"shocks":0,"nonshocks":0}; last={}
    catalog=[(key(VERSION,r),r) for r in rules()] if measure_rules else []
    for i,d in enumerate(sessions):
        if not start<=d<=end:continue
        f=features(rows,market,sessions,i)
        if not f:continue
        if liquidity_cutoffs is not None and (d not in liquidity_cutoffs or f["turnover"]>liquidity_cutoffs[d]):continue
        counts["valid_days"]+=1;counts["shocks"]+=shock(f);counts["nonshocks"]+=not shock(f)
        split="issuer_holdout" if cohort(sym)=="issuer_holdout" else ("time_holdout" if d>=split_date else "development")
        for rid,r in catalog:
            if not matches(r,f) or i<=last.get(rid,-1):continue
            j=i+r["horizon"]
            if j>=len(sessions) or sessions[j]>end or (split=="development" and sessions[j]>=split_date):continue
            last[rid]=j
            add(stats,rid,split,sym,d,window(rows,market,sessions,i+1,r["horizon"]),r["direction"])
    return counts

def event_rules(e,f,low):
    if not is_fundamental_event(e) or low is not True:return []
    tier,fam=e["tier"],e["family"];size=e.get("materiality")
    names=[f"fundamental:{tier}:{fam}",f"fundamental:{tier}:ALL"]
    if finite(size):
        for t in (.05,.2,.5):
            if size>=t:names.append(f"fundamental:{tier}:{fam}:MAT_GE_{t}")
    return names


def register(state,e,now,signal_day,f=None,low=None):
    now=clock(now);seen=clock(e["first_seen"]);published=clock(e["published_at"])
    if not published<=seen<=now or e["family"] not in FAMILIES or e["tier"] not in ("reported_snapshot","authorized_disclosure","news_lead","market_proxy"):
        raise ValueError("invalid event clock or taxonomy")
    if not is_fundamental_event(e):return False
    eid=key(VERSION,e["symbol"],e["id"]);known=state.setdefault("event_seen",{})
    if eid in known:return False
    group=key("group",e["symbol"],e["tier"],e["family"],signal_day)
    if group in known:
        known[eid]=now.isoformat();return False
    pending=state.setdefault("pending",{})
    if len(pending)>=2500:return False
    known[eid]=now.isoformat(); known[group]=now.isoformat()
    pending[eid]={"symbol":e["symbol"],"signal_day":signal_day,"registered":now.isoformat(),
        "published_at":published.isoformat(),"first_seen":seen.isoformat(),"tier":e["tier"],"family":e["family"],
        "fundamental_scope":True,"rules":event_rules(e,f,low),"horizons":list(HORIZONS),"pre_event_shock":bool(f and shock(f)),
        "materiality":e.get("materiality"),"low_liquidity":low is True,"attribution":"NOT_ESTABLISHED"}
    from fsi_exit import register as register_exit
    register_exit(pending[eid])
    return True

def settle(state,series,market,sessions,today):
    receipts=[]
    for eid,p in list(state.get("pending",{}).items()):
        sym=p["symbol"]; rows=series.get(sym)
        if rows is None:
            if (date.fromisoformat(today)-date.fromisoformat(p["signal_day"])).days<50:continue
            rows={}
        ix=next((i for i,d in enumerate(sessions) if d>p["signal_day"]),None)
        if ix is None:continue
        for h in list(p["horizons"]):
            if ix+h-1>=len(sessions) or sessions[ix+h-1]>=today:continue
            end=sessions[ix+h-1]; result=window(rows,market,sessions,ix,h)
            if result is None and (date.fromisoformat(today)-date.fromisoformat(end)).days<10:continue
            block=(date.fromisoformat(p["signal_day"])-date.fromisoformat(state["anchor"])).days//30
            split=f"forward_{block:04d}"
            control=[]
            for other in p.get("controls",[]):
                v=window(series.get(other,{}),market,sessions,ix,h)
                if v:control.append(v["gross"])
            for r in p["rules"]:
                dedup=key("forward-window",r,sym,sessions[ix],h)
                if dedup in state.setdefault("settled_windows",{}):continue
                state["settled_windows"][dedup]=end
                for direction in (1,-1):
                    rid=f"{r}:H{h}:D{direction}"
                    add(state.setdefault("forward_stats",{}),rid,split,sym,end,result,direction)
                    if result:
                        breadth=state.setdefault("forward_breadth",{}).setdefault(rid,{})
                        group=issuer_key(sym)
                        breadth[group]=breadth.get(group,0)+1
                    if result:
                        compare={"gross":result["gross"]-mean(control),"index":0} if control else None
                        add(state.setdefault("control_stats",{}),rid,split,sym,end,compare,direction)
            for pr in p.get("price_rules",[]):
                if pr["horizon"]!=h:continue
                rid="price:"+pr["id"]
                dedup=key("price-forward-window",rid,sym,sessions[ix],h)
                if dedup in state.setdefault("settled_windows",{}):continue
                state["settled_windows"][dedup]=end
                direction=pr["direction"]
                add(state.setdefault("forward_stats",{}),rid,split,sym,end,result,direction)
                if result:
                    breadth=state.setdefault("forward_breadth",{}).setdefault(rid,{})
                    group=issuer_key(sym)
                    breadth[group]=breadth.get(group,0)+1
                    add(state.setdefault("control_stats",{}),rid,split,sym,end,{"gross":result["gross"]-mean(control),"index":0} if control else None,direction)
            # Shock is the measured outcome, never a selection predicate.
            def shock_path(bars):
                fs=[features(bars,market,sessions,j) for j in range(ix,ix+h)]
                if any(f is None for f in fs):return None
                return [{"session":sessions[ix+k],"excess_bps":round(f["excess"]*10000,2)} for k,f in enumerate(fs) if shock(f)]
            observed_shocks=shock_path(rows) if result and p.get("fundamental_scope") else None
            if observed_shocks is not None and (p.get("low_liquidity") or p.get("ownership_scope")):
                peer_shocks=[v for q in p.get("controls",[]) if (v:=shock_path(series.get(q,{}))) is not None]
                for rid in p["rules"]+[("fundamental:"+x["id"]) for x in p.get("fundamental_rules",[]) if x["horizon"]==h]:
                    by_h=state.setdefault("fundamental_shock_outcomes",{}).setdefault(rid,{}).setdefault(str(h),{})
                    group=by_h.setdefault(cohort(sym),{"windows":0,"up_shocks":0,"down_shocks":0,"paired":0,"paired_up":0,"paired_down":0,"peer_up":0.,"peer_down":0.,"days":{},"issuers":{}})
                    sd=key("fundamental-shock-window",rid,sym,sessions[ix],h)
                    if sd in state.setdefault("settled_windows",{}):continue
                    state["settled_windows"][sd]=end
                    up=int(any(x["excess_bps"]>0 for x in observed_shocks));down=int(any(x["excess_bps"]<0 for x in observed_shocks))
                    group["windows"]+=1;group["up_shocks"]+=up;group["down_shocks"]+=down
                    if peer_shocks:
                        group["paired"]+=1;group["paired_up"]+=up;group["paired_down"]+=down
                        group["peer_up"]+=mean(int(any(x["excess_bps"]>0 for x in v)) for v in peer_shocks)
                        group["peer_down"]+=mean(int(any(x["excess_bps"]<0 for x in v)) for v in peer_shocks)
                        group["days"][sessions[ix]]=1;group["issuers"][sym]=1
            for pr in p.get("fundamental_rules",[]):
                if pr["horizon"]!=h:continue
                rid="fundamental:"+pr["id"]
                dedup=key("fundamental-forward-window",rid,sym,sessions[ix],h)
                if dedup in state.setdefault("settled_windows",{}):continue
                state["settled_windows"][dedup]=end
                direction=pr["direction"]
                if cohort(sym)=="development":
                    add(state.setdefault("fundamental_development_stats",{}),rid,split,sym,end,result,direction)
                else:
                    # Independent issuer holdout never influences mutation.
                    add(state.setdefault("forward_stats",{}),rid,split,sym,end,result,direction)
                    if result:
                        breadth=state.setdefault("forward_breadth",{}).setdefault(rid,{})
                        breadth[sym]=breadth.get(sym,0)+1
                        add(state.setdefault("control_stats",{}),rid,split,sym,end,{"gross":result["gross"]-mean(control),"index":0} if control else None,direction)
            exit_research=None
            if h==20 and p.get("exit_research"):
                from fsi_exit import settle as settle_exit
                exit_research=settle_exit(state,p,rows,market,sessions[ix:ix+h],split)
                if exit_research is not None:exit_research["entry_hypothesis_ids"]=[r["id"] for r in p.get("fundamental_rules",[])]
            receipts.append({"id":eid,"symbol":sym,"family":p["family"],"tier":p["tier"],"horizon":h,"entry":sessions[ix],"exit":end,
                "ownership_rule_ids":[r["id"] for r in p.get("fundamental_rules",[]) if r["horizon"]==h and r["id"].startswith("ownership_supply:")],"synthesis_rule_ids":[r["id"] for r in p.get("fundamental_rules",[]) if r["horizon"]==h and r["id"].startswith("synthesis:")],"ownership_source":p.get("ownership_source"),"discovery_rule_ids":[r["id"] for r in p.get("fundamental_rules",[]) if r["horizon"]==h and r["id"].startswith("discovery:")],"outcome":result,"exit_research":exit_research,"observed_price_shocks":observed_shocks,"matched_control_count":len(control),"matched_control_difference_bps":round(result["gross"]-mean(control),2) if result and control else None,"status":"MEASURED" if result else "UNVERIFIED","attribution":"NOT_ESTABLISHED"})
            p["horizons"].remove(h)
        if not p["horizons"]:del state["pending"][eid]
    return receipts
