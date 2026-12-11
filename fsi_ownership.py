"""Independent, prospectively observed ownership/supply research; no price predictors."""
from datetime import timedelta
from itertools import combinations
from fsi_engine import clock, finite, key
try:
    from fsi_engine import issuer_key
except ImportError:
    def issuer_key(sym):return sym

VERSION = "OWNERSHIP_SUPPLY_V1"
LEVELS = {"nonfloat_proxy": (.5,.7,.85), "insider_fraction": (.1,.25,.5),
          "institution_fraction": (.25,.5,.75), "largest_reported_owner": (.05,.1,.25),
          "float_contraction": (.02,.05,.1), "float_expansion": (.02,.05,.1),
          "insider_buy_fraction": (.001,.005,.02), "insider_sell_fraction": (.001,.005,.02),
          "shares_contraction": (.02,.05,.1), "shares_expansion": (.02,.05,.1)}
FIELDS = tuple(LEVELS)
MAX_PENDING = 96
MAX_AGE = 45


def fraction(x):
    return float(x) if finite(x) and 0 <= x <= 1 else None


def ratio(a,b):
    return fraction(a/b) if finite(a) and finite(b) and b>0 else None


def state_for(state):
    return state.setdefault("ownership_research", {"version":VERSION,"cycle":0,"snapshots":{},
        "last_registration":{}, "source_counts":{}, "registered":0, "deferred":0})


def count(book,source):
    book["source_counts"][source]=book["source_counts"].get(source,0)+1


def values(structure, prior=None):
    f=ratio(structure.get("floatShares"),structure.get("sharesOutstanding"))
    out={"nonfloat_proxy":1-f if f is not None else None,
         "insider_fraction":fraction(structure.get("heldPercentInsiders")),
         "institution_fraction":fraction(structure.get("heldPercentInstitutions"))}
    if prior:
        old=ratio(prior.get("floatShares"),prior.get("sharesOutstanding"))
        if old is not None and f is not None and old>0:
            delta=(f-old)/old
            if delta<0:out["float_contraction"]=-delta
            if delta>0:out["float_expansion"]=delta
        n,o=structure.get("sharesOutstanding"),prior.get("sharesOutstanding")
        # A large count change with unchanged float ratio may be a split.
        # Do not make a supply claim without an independently changing ratio.
        if finite(n) and finite(o) and o>0 and f is not None and old is not None and abs(f-old)>.005:
            delta=(n-o)/o
            if delta<0:out["shares_contraction"]=-delta
            if delta>0:out["shares_expansion"]=delta
    return {k:v for k,v in out.items() if finite(v)}


def catalog():
    singles=[((k,t),) for k,ts in LEVELS.items() for t in ts]
    pairs=[((a,x),(b,y)) for a,b in combinations(FIELDS,2)
           for x in LEVELS[a] for y in LEVELS[b]]
    return singles+pairs


def active_rules(cycle):
    all_rules=catalog()
    # Every single threshold is always tested; rotate pair conditions fairly.
    start=(max(0,cycle-1)*12) % (len(all_rules)-30)
    pairs=all_rules[30:]
    return all_rules[:30]+[pairs[(start+i)%len(pairs)] for i in range(12)]


def rule_ids(vals,cycle,source="YAHOO",alternatives=()):
    hits=[];seen=set()
    for conditions in list(active_rules(cycle))+list(alternatives):
        if all(finite(vals.get(k)) and vals[k]>=t for k,t in conditions):
            name="ownership_supply:"+key(VERSION,source,conditions)
            if name in seen:continue
            seen.add(name)
            for h in (5,10,20):
                for direction in (1,-1):
                    hits.append({"id":name+f":H{h}:D{direction}","horizon":h,"direction":direction,"conditions":conditions})
    return hits


def extra_targets(state,names,excluded,now,budget=2):
    book=state.get("ownership_research",{}); snaps=book.get("snapshots",{})
    candidates=[]
    for sym, sources in snaps.items():
        if sym not in names or sym in excluded:continue
        recent=[]
        for snap in sources.values():
            try:
                if not timedelta(0)<=clock(now)-clock(snap["observed_at"])<=timedelta(days=MAX_AGE):continue
            except (KeyError,TypeError,ValueError):continue
            recent.append(snap.get("values",{}))
        if any(v.get("nonfloat_proxy",0)>=.5 or v.get("insider_fraction",0)>=.1 or
               v.get("largest_reported_owner",0)>=.05 or v.get("institution_fraction",0)>=.5 for v in recent):
            candidates.append(sym)
    attempts=book.get("extra_attempts",{})
    return sorted(candidates,key=lambda s:(attempts.get(s, ""),s))[:budget]


def ingest(state,sym,source,vals,observed,structure=None):
    book=state_for(state); sources=book["snapshots"].setdefault(sym,{})
    old=sources.get(source)
    if old and clock(old["observed_at"])>=clock(observed):return
    safe={k:float(v) for k,v in vals.items() if k in LEVELS and finite(v) and v>=0}
    if not safe:return
    sources[source]={"observed_at":clock(observed).isoformat(),"values":safe}
    if structure is not None:sources[source]["structure"]={k:v for k,v in structure.items() if finite(v)}
    count(book,source)


def register_cycle(state,snapshots,external,events,features,selected,observed,day,extra=()):
    book=state_for(state);book["cycle"]+=1
    for sym in extra:book.setdefault("extra_attempts",{})[sym]=clock(observed).isoformat()
    candidates=[]
    for sym,snap in snapshots.items():
        structure=snap.get("structure",{})
        old=book["snapshots"].get(sym,{}).get("YAHOO",{})
        prior=old.get("structure") if old and clock(observed)-clock(old["observed_at"])<=timedelta(days=MAX_AGE) else None
        vals=values(structure,prior)
        if vals:
            ingest(state,sym,"YAHOO",vals,observed,structure)
            candidates.append((sym,"YAHOO",vals,"snapshot"))
    for row in external:
        sym,source=row["symbol"],row["source"]
        vals=row["values"]
        # Source-specific comparisons; never subtract different holdings categories.
        old=book["snapshots"].get(sym,{}).get(source,{})
        vals=dict(vals)
        total=snapshots.get(sym,{}).get("structure",{}).get("sharesOutstanding")
        for raw,dest in (("buy_shares","insider_buy_fraction"),("sell_shares","insider_sell_fraction")):
            n=vals.pop(raw,None)
            f=ratio(n,total)
            if f is not None:vals[dest]=f
        a,b=vals.get("nonfloat_proxy"),old.get("values",{}).get("nonfloat_proxy")
        if a is not None and b is not None and b<1 and clock(observed)-clock(old["observed_at"])<=timedelta(days=MAX_AGE):
            delta=(b-a)/(1-b)
            if delta<0:vals["float_contraction"]=-delta
            if delta>0:vals["float_expansion"]=delta
        ingest(state,sym,source,vals,row.get("observed_at",observed))
        candidates.append((sym,source,vals,row.get("id","snapshot")))
    # Broad public table is cached per issuer; use only fresh observations and
    # register on first actual research observation, never retroactively.
    for sym in sorted(set(selected)|set(snapshots)|set(extra)):
        for source,snap in book["snapshots"].get(sym,{}).items():
            if source=="BIST_PUBLIC_FLOAT" and clock(observed)-clock(snap["observed_at"])<=timedelta(days=7):
                candidates.append((sym,source,snap["values"],"snapshot"))
    receipts=[]
    docs=book.setdefault("document_registered",{})
    for k,v in list(docs.items()):
        if clock(observed)-clock(v)>timedelta(days=45):del docs[k]
    alternatives=book.setdefault("alternative_conditions",{})
    registry=book.setdefault("rule_registry",{})
    outcomes=state.get("fundamental_shock_outcomes",{})
    # Only mature development evidence may spawn a threshold alternative.
    for rid,meta in list(registry.items()):
        if len(alternatives)>=48:break
        h=meta["horizon"];g=outcomes.get("fundamental:"+rid,{}).get(str(h),{}).get("development",{})
        n=g.get("paired",0);side="up" if meta["direction"]>0 else "down"
        if n<30 or len(g.get("days",{}))<20 or len(g.get("issuers",{}))<8 or g.get("paired_"+side,0)>g.get("peer_"+side,0):continue
        conditions=meta["conditions"]
        for scale in (.75,1.25):
            new=tuple((k,round(t*scale,6)) for k,t in conditions)
            aid=key(meta["source"],new)
            if len(alternatives)<48 and aid not in alternatives and all(0<t<=1 for _,t in new):
                alternatives[aid]={"source":meta["source"],"conditions":new,"parent":rid}
    event_syms={e.get("symbol") for e in events}
    pending=state["pending"]
    for sym,source,vals,ident in candidates:
        if sym not in features:continue
        docid=key(source,sym,ident) if ident!="snapshot" else None
        if docid and docid in docs:continue
        if any(p.get("ownership_scope") and p["symbol"]==sym and p.get("ownership_source")==source for p in pending.values()):continue
        last=book["last_registration"].get(sym+"|"+source,{})
        fingerprint=key(vals,ident)
        if last and (last["fingerprint"]==fingerprint and
             (ident!="snapshot" or clock(observed)-clock(last["at"])<timedelta(days=30))):continue
        if last and clock(observed)-clock(last["at"])<timedelta(days=1):continue
        rules=rule_ids(vals,book["cycle"],source,[tuple(tuple(c) for c in x["conditions"]) for x in alternatives.values() if x["source"]==source])
        if not rules:continue
        if len(pending)>=2500 or sum(bool(p.get("ownership_scope")) for p in pending.values())>=MAX_PENDING:
            book["deferred"]+=1;continue
        # Keep separate event namespace and controls; price is outcome/control only.
        eid=key(VERSION,sym,source,day,fingerprint)
        if eid in pending:continue
        peers=[q for q in selected if q!=sym and q in features and q not in event_syms and issuer_key(q)!=issuer_key(sym)]
        peers=sorted(peers,key=lambda q:abs(features[q]["turnover"]/features[sym]["turnover"]-1))[:3]
        p={"symbol":sym,"signal_day":day,"registered":clock(observed).isoformat(),"published_at":clock(observed).isoformat(),
           "first_seen":clock(observed).isoformat(),"tier":"reported_snapshot","family":"ownership_supply",
           "fundamental_scope":True,"ownership_scope":True,"rules":[],"fundamental_rules":rules,
           "horizons":[5,10,20],"low_liquidity":False,"materiality":None,"controls":peers,"attribution":"NOT_ESTABLISHED",
           "ownership_source":source,"ownership_values":vals,"ownership_document":ident if docid else None}
        from fsi_exit import register
        register(p)
        pending[eid]=p;book["registered"]+=1
        if docid:docs[docid]=clock(observed).isoformat()
        for r in rules:registry.setdefault(r["id"],{"source":source,"conditions":r["conditions"],"direction":r["direction"],"horizon":r["horizon"]})
        book["last_registration"][sym+"|"+source]={"fingerprint":fingerprint,"at":clock(observed).isoformat()}
        receipts.append({"id":eid,"symbol":sym,"source":source,"values":vals,"rule_ids":[r["id"] for r in rules],"rules":len(rules)})
    return receipts


def due_targets(state,excluded,budget=12):
    pending=state.get("pending",{});book=state_for(state)
    checks=book.setdefault("price_attempts",{})
    symbols={s for p in pending.values() if p.get("ownership_scope") for s in [p["symbol"],*p.get("controls",[])]}
    due=sorted(symbols-set(excluded),key=lambda s:(checks.get(s,0),s))[:budget]
    for s in due:checks[s]=book["cycle"]+1
    for s in list(checks):
        if s not in symbols:del checks[s]
    return due

def overview(state):
    b=state_for(state)
    result=state.get("fundamental_shock_outcomes",{})
    outcomes={k:v for k,v in result.items() if k.startswith("fundamental:ownership_supply:")}
    return {"version":VERSION,"scope":"FUNDAMENTAL_ONLY_ALL_LIQUIDITIES","cycle":b["cycle"],
            "issuers_seen":len(b["snapshots"]),"source_counts":b["source_counts"],
            "pending":sum(bool(p.get("ownership_scope")) for p in state.get("pending",{}).values()),
            "registered":b["registered"],"deferred":b["deferred"],"rule_conditions":len(catalog()),
            "active_conditions":len(active_rules(b["cycle"])),"alternative_conditions":len(b.get("alternative_conditions",{})),"registered_rule_definitions":len(b.get("rule_registry",{})),"outcome_rule_count":len(outcomes),
            "status":"PROSPECTIVE_RESEARCH_ONLY","source_separated_rules":True,"no_positive_result_policy":"TRY_NEW_THRESHOLDS_AND_FORMULAS_AFTER_VERIFIED_COVERAGE","trade_authorized":False,"causality_proven":False}
