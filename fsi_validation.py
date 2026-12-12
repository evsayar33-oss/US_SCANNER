"""Versioned research-only evaluation. Dates are clusters, not independent trades."""
from itertools import combinations
from math import sqrt
from statistics import mean, stdev, NormalDist
import numpy as np

POLICY="FSI_EVAL_2"
# Exploratory sample floors, not universal statistical assurance.
FLOORS={"development":(20,8,30,.80,.30),"time_holdout":(12,5,18,.80,.35),
        "issuer_holdout":(12,5,18,.80,.35),"forward":(8,5,12,.80,.35),
        "archival":(12,5,18,.80,.35)}

def stats(item,split="development",cost=70,control=False):
    days=item["days"]; n=sum(x[0] for x in days.values()); issuers=item["issuers"]
    if not n:return {"marks":0,"missing":item["missing"],"status":"INSUFFICIENT"}
    raw=np.array([v[1]/v[0] for _,v in sorted(days.items())]); excess=np.array([v[2]/v[0] for _,v in sorted(days.items())])
    coverage=n/(n+item["missing"]); share=max(issuers.values())/n
    limits=FLOORS.get("forward" if split.startswith("forward_") else split,FLOORS["archival"])
    eligible=len(raw)>=limits[0] and len(issuers)>=limits[1] and n>=limits[2] and coverage>=limits[3] and share<=limits[4]
    # Matched peer difference is already a comparative return; do not deduct
    # the same transaction cost again or pretend it is a separately traded position.
    effective=0 if control else cost
    status="INSUFFICIENT" if not eligible else ("BROAD_SAMPLE_POSITIVE_SCREEN_ONLY" if raw.mean()>effective and excess.mean()>effective else "NO_PASS")
    blocks=np.array_split(np.arange(len(excess)),max(1,len(excess)//5))
    ci=None
    if len(blocks)>=4:
        rng=np.random.default_rng(27)
        vals=[]
        for _ in range(300):
            ids=np.concatenate([blocks[i] for i in rng.integers(0,len(blocks),len(blocks))])
            vals.append(float(excess[ids].mean()-effective))
        ci=[round(float(v),2) for v in np.quantile(vals,[.05,.95])]
    # Add an exact 1×/2× pair for this evaluation while retaining the
    # established 35/70/150 sensitivity outputs and original candidate gates.
    # A peer-control differential is not a traded strategy leg.
    cost_review = {"status": "NOT_APPLICABLE_MATCHED_CONTROL"} if control else {
        "status": "MODELED_ROUND_TRIP_SCENARIOS_NOT_FILLS",
        "base_1x_cost_bps": cost,
        "stress_2x_cost_bps": 2 * cost,
        "net_1x_bps": round(float(raw.mean() - cost), 2),
        "net_2x_bps": round(float(raw.mean() - 2 * cost), 2),
        "excess_1x_bps": round(float(excess.mean() - cost), 2),
        "excess_2x_bps": round(float(excess.mean() - 2 * cost), 2),
        "positive_at_2x": bool(raw.mean() > 2 * cost and excess.mean() > 2 * cost),
        "stress_is_research_veto": False,
    }
    return {"marks":n,"days":len(raw),"issuers":len(issuers),"coverage":round(coverage,4),"max_issuer_share":round(share,4),
            "research_cost_review":cost_review,
            "median_excess_bps":round(float(np.median(excess)),2),
            "net_bps_by_cost":{str(c):round(float(raw.mean()-c),2) for c in (35,70,150)},
            "excess_bps_by_cost":{str(c):round(float(excess.mean()-c),2) for c in (35,70,150)},
            "positive_day_fraction_stress":round(float(np.mean((raw>150)&(excess>150))),4),
            "stress_positive":bool(raw.mean()>150 and excess.mean()>150),
            "excess_ci90_bps_exploratory":ci,"status":status,"policy":POLICY,
            "evaluation_cost_bps":effective,"missing":item["missing"]}

def pbo_dsr(historical,catalog,net_aligned=False):
    # Same horizon, same development calendar, no missing->zero conversion.
    # These are event-conditioned daily cluster proxies, NOT portfolio Sharpe or ACCEPT evidence.
    result={}
    for h in sorted({r["horizon"] for r in catalog}):
        chosen={r["id"]:historical.get(r["id"],{}).get("development",{}).get("days",{}) for r in catalog if r["horizon"]==h}
        chosen={k:{d:r for d,r in v.items() if r[0]>=5} if net_aligned else v for k,v in chosen.items()}
        chosen={k:v for k,v in chosen.items() if len(v)>=24}
        if len(chosen)<4:
            result[str(h)]={"status":"INSUFFICIENT_ALIGNED_RULES"};continue
        dates=sorted(set.intersection(*(set(v) for v in chosen.values())))
        # Non-overlapping horizon proxy for dependence; never fill missing dates.
        dates=dates[::h]
        if len(dates)<36:
            result[str(h)]={"status":"INSUFFICIENT_COMMON_DATES","aligned_dates":len(dates),"rules":len(chosen)};continue
        x=np.array([[v[d][2]/v[d][0]-(0 if net_aligned else 70) for k,v in chosen.items()] for d in dates])
        if np.any(np.std(x,axis=0)<1e-8):
            result[str(h)]={"status":"INSUFFICIENT_VARIATION","aligned_dates":len(dates),"rules":len(chosen)};continue
        blocks=np.array_split(np.arange(len(dates)),6)
        def sr(a):
            return np.mean(a,axis=0)/np.maximum(np.std(a,axis=0,ddof=1),1e-9)
        bad=0; total=0
        for train in combinations(range(6),3):
            tr=np.concatenate([blocks[i] for i in train]); te=np.concatenate([blocks[i] for i in range(6) if i not in train])
            winner=int(np.argmax(sr(x[tr]))); oos=sr(x[te]); rank=(np.sum(oos<oos[winner])+.5*np.sum(oos==oos[winner]))/len(oos)
            bad+=rank<=.5;total+=1
        # Deflated Sharpe proxy (Bailey/Lopez de Prado): use number of tested
        # variants as conservative trial count; non-normal moments measured.
        norms=sr(x); j=int(np.argmax(norms)); y=x[:,j]; s=float(norms[j]); k=len(chosen)
        nd=NormalDist();gamma=.5772156649
        benchmark=float(np.std(norms,ddof=1))*((1-gamma)*nd.inv_cdf(1-1/k)+gamma*nd.inv_cdf(1-1/(k*np.e)))
        z=(y-y.mean())/max(float(y.std()),1e-9);skew=float(np.mean(z**3));kurt=float(np.mean(z**4))
        variance=1-skew*s+(kurt-1)*s*s/4
        dsr=nd.cdf((s-benchmark)*sqrt(len(y)-1)/sqrt(variance)) if variance>0 else None
        result[str(h)]={"status":"EXPLORATORY_ALIGNED_OPPORTUNITY_PROXY" if net_aligned else "EXPLORATORY_ALIGNED_EVENT_PROXY","pbo":round(bad/total,4),"dsr":round(dsr,4) if dsr is not None else None,
                        "aligned_dates":len(dates),"rules":k,"splits":total}
    return result

def ml_evaluation(samples):
    """Frozen one-horizon logistic benchmark; no ticker feature or in-sample report."""
    # Deduplicate event rows per symbol/date; keep chronological holdout and unseen issuer.
    from fsi_engine import cohort
    rows=sorted(samples.values(),key=lambda r:r["exit"])
    if len(rows)<100:return {"status":"INSUFFICIENT_MATURED_EVENTS","samples":len(rows)}
    split=rows[int(len(rows)*.7)]["entry"]
    train=[r for r in rows if r["exit"]<split and cohort(r["symbol"])=="development"]
    test=[r for r in rows if r["entry"]>=split and cohort(r["symbol"])=="issuer_holdout"]
    if len(train)<50 or len(test)<20 or len({r["symbol"] for r in test})<5:
        return {"status":"INSUFFICIENT_INDEPENDENT_ML_SAMPLE","train":len(train),"test":len(test)}
    def vector(r):
        return [r.get("materiality") or 0.,int(r.get("materiality") is not None),int(r.get("pre_event_shock",False)),
                int(r.get("low_liquidity",False)),int(r["tier"]=="authorized_disclosure"),int(r["tier"]=="reported_snapshot")]
    X=np.array([vector(r) for r in train],dtype=float);Y=np.array([r["positive"] for r in train],dtype=float)
    if min(Y.sum(),len(Y)-Y.sum())<10:return {"status":"INSUFFICIENT_LABEL_DIVERSITY"}
    center=X.mean(0);scale=np.maximum(X.std(0),.1);X=np.column_stack([np.ones(len(X)),np.clip((X-center)/scale,-10,10)])
    w=np.zeros(X.shape[1])
    def sigmoid(x):return 1/(1+np.exp(-np.clip(x,-30,30)))
    for _ in range(300):w-=.05*(X.T@(sigmoid(X@w)-Y)/len(Y)+.01*np.r_[0,w[1:]])
    T=np.array([vector(r) for r in test],dtype=float); p=sigmoid(np.column_stack([np.ones(len(T)),np.clip((T-center)/scale,-10,10)])@w)
    actual=np.array([r["positive"] for r in test],dtype=float)
    loss=float(np.mean((p-actual)**2)); base=float(np.mean((Y.mean()-actual)**2))
    return {"status":"OOS_EXPLORATORY","train":len(train),"test":len(test),"cutoff":split,"brier":round(loss,5),"baseline_brier":round(base,5),"beats_baseline":loss<base,
            "trade_authorized":False}

def build_panel(sym,rows,market,sessions,start,end,split_date,cutoffs,panel):
    """Aligned opportunity rows, cash proxy only when a valid opportunity had no signal."""
    from fsi_engine import cohort,features,window,rules,key,VERSION,matches
    if cohort(sym)!="development":return
    catalog=[(key(VERSION,r),r) for r in rules()]
    for i,d in enumerate(sessions):
        if not start<=d<=end or d>=split_date or d not in cutoffs:continue
        f=features(rows,market,sessions,i)
        if not f or f["turnover"]>cutoffs[d]:continue
        windows={}
        for h in {r["horizon"] for _,r in catalog}:
            if i+h<len(sessions) and sessions[i+h]<split_date and sessions[i+h]<=end:
                w=window(rows,market,sessions,i+1,h)
                if w:windows[h]=w
        for rid,r in catalog:
            w=windows.get(r["horizon"])
            if not w:continue
            value=r["direction"]*(w["gross"]-w["index"])-70 if matches(r,f) else 0.
            a=panel.setdefault(rid,{"development":{"days":{}}})["development"]["days"].setdefault(d,[0,0.,0.])
            a[0]+=1;a[2]=round(a[2]+value,3)
