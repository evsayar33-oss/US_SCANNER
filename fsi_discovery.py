"""Fundamental-only autonomous research. Market prices are outcomes, not triggers."""
from math import comb,gcd
from itertools import combinations
from functools import lru_cache
from fsi_engine import key,finite,HORIZONS,summary,is_fundamental_event
VERSION="FSI_FUNDAMENTAL_DISCOVERY_2"
EVENT_FAMILIES=("financial","contract","ownership","regulatory","valuation","macro")
TIERS=("authorized_disclosure","reported_snapshot","news_lead")
MODES=("all","any","majority","mean_score")
METRICS=("revenue","net_income","ebitda","operating_income","debt","cash","equity","free_cash_flow")
THRESHOLDS={"materiality":(.05,.2,.5),"directional_change":(.05,.2,.5),"float_ratio":(.1,.3,.6),
 "debt_equity":(.2,.5,1.),"operating_margin":(.05,.15,.3),"net_margin":(.05,.15,.3),
 "ebitda_margin":(.05,.15,.3),"fcf_margin":(.05,.15,.3),"cash_debt":(.1,.3,.6),
 "cash_equity":(.1,.3,.6),"return_on_equity":(.02,.05,.1),"debt_ebitda":(1.,3.,5.),
 "other_event_count":(1.,2.,3.)}
THRESHOLDS.update({f"{k}_{m}":(.05,.2,.5) for k in METRICS for m in ("yoy","qoq","growth_acceleration")})
EVENT_FEATURES=tuple(THRESHOLDS)
SIGNED={f for f in EVENT_FEATURES if f.endswith(("_yoy","_qoq","_acceleration","_margin"))}|{"directional_change","return_on_equity"}
METHODS=("above","below","negative","absolute")
BUDGET=6
MAX_ACTIVE=256
MAX_SEEN=100000
MAX_MUTATIONS=512

def recipe_id(r):
    core={k:v for k,v in r.items() if k not in ("id","parent","origin")}
    core["conditions"]=sorted(core["conditions"],key=lambda c:(c["feature"],c["method"],c["threshold"]))
    return key(VERSION,core)

def methods(feature):
    return METHODS if feature in SIGNED else METHODS[:2]

@lru_cache(maxsize=5)
def feature_groups(depth):
    groups={}
    for subset in combinations(EVENT_FEATURES,depth):
        groups.setdefault(sum(f in SIGNED for f in subset),[]).append(subset)
    return tuple((k,tuple(v)) for k,v in sorted(groups.items()))

def generated(index,lane="event"):
    if lane!="event":raise ValueError("technical lane retired")
    baseline=len(EVENT_FAMILIES)*len(TIERS)*len(HORIZONS)*2
    if index<baseline*5:depth=index%5;rank=index//5
    else:depth=1+(index-baseline*5)%4;rank=baseline+(index-baseline*5)//4
    modes=MODES if depth>1 else ("all",)
    common=3**depth*len(modes)*len(HORIZONS)*2*len(EVENT_FAMILIES)*len(TIERS)
    blocks=[(subsets,len(subsets)*common*4**signed*2**(depth-signed)) for signed,subsets in feature_groups(depth)]
    total=sum(size for _,size in blocks)
    if rank>=total:raise StopIteration
    stride=max(1,int(key(VERSION,depth,"stride"),16)%total)
    while gcd(stride,total)!=1:stride+=1
    n=(rank*stride+int(key(VERSION,depth,"offset"),16))%total
    for subsets,size in blocks:
        if n<size:break
        n-=size
    def take(radix):
        nonlocal n
        n,v=divmod(n,radix);return v
    subset=subsets[take(len(subsets))]
    conditions=[{"feature":f,"method":methods(f)[take(len(methods(f)))],"threshold":THRESHOLDS[f][take(3)]} for f in subset]
    r={"lane":"event","family":EVENT_FAMILIES[take(len(EVENT_FAMILIES))],"tier":TIERS[take(len(TIERS))],
       "conditions":conditions,"mode":modes[take(len(modes))],"horizon":HORIZONS[take(len(HORIZONS))],"direction":(1,-1)[take(2)],"origin":"grammar"}
    r["id"]=recipe_id(r);return r

def mutation(r,kind,origin="development_failure"):
    child={**r,"conditions":[dict(c) for c in r["conditions"]],"parent":r["id"],"origin":origin}
    if kind=="reverse":child["direction"]=-r["direction"]
    elif kind=="horizon":child["horizon"]=HORIZONS[(HORIZONS.index(r["horizon"])+1)%len(HORIZONS)]
    elif kind=="family":child["family"]=EVENT_FAMILIES[(EVENT_FAMILIES.index(r["family"])+1)%len(EVENT_FAMILIES)]
    elif kind=="method" and child["conditions"]:
        c=child["conditions"][0];m=methods(c["feature"]);c["method"]=m[(m.index(c["method"])+1)%len(m)]
    elif kind in ("relax","tighten") and child["conditions"]:
        c=child["conditions"][0];base=THRESHOLDS[c["feature"]]
        c["threshold"]=round(max(min(base)/4,min(max(base)*4,c["threshold"]*(.75 if kind=="relax" else 1.25))),6)
    elif kind=="drop" and child["conditions"]:
        child["conditions"].pop()
        if len(child["conditions"])<=1:child["mode"]="all"
    elif kind=="mode" and len(child["conditions"])>1:
        child["mode"]=MODES[(MODES.index(r["mode"])+1)%len(MODES)]
    elif kind=="add" and len(child["conditions"])<4:
        used={c["feature"] for c in child["conditions"]}
        available=[f for f in EVENT_FEATURES if f not in used]
        index=int(key(VERSION,r["id"],"add"),16)%len(available)
        f=available[index];child["conditions"].append({"feature":f,"method":methods(f)[0],"threshold":THRESHOLDS[f][1]})
    else:return None
    child["id"]=recipe_id(child)
    return child if child["id"]!=r["id"] else None

def init(state):
    old=state.get("discovery")
    if old and old.get("version")!=VERSION:
        state.setdefault("retired_discovery",{})[old.get("version","unknown")]=old
        state.pop("discovery")
    return state.setdefault("discovery",{"version":VERSION,"cursor":0,"event_active":{},"event_waiting":{},
        "seen":{},"mutations":[],"counts":{},"cycle":0,"recent":[]})

def count(s,k,n=1):s["counts"][k]=s["counts"].get(k,0)+n

def refill_mutations(s):
    """Reconstruct queued children from compact, durable parent definitions.
    A full queue defers work; it does not erase research opportunities.
    """
    backlog=s.setdefault("deferred_mutations",{})
    queued={c["id"] for c in s["mutations"]}
    for token,row in list(backlog.items())[:MAX_MUTATIONS]:
        remaining=[]
        for kind in row["kinds"]:
            c=mutation(row["recipe"],kind,row["origin"])
            if not c or c["id"] in s["seen"] or c["id"] in queued:
                continue
            if len(s["mutations"])>=MAX_MUTATIONS:
                remaining.append(kind)
                continue
            s["mutations"].append(c);queued.add(c["id"])
            count(s,row["origin"]+"_variants_queued")
        if remaining:row["kinds"]=remaining
        else:del backlog[token]
        if len(s["mutations"])>=MAX_MUTATIONS:break


def admission_plan(s):
    """Adjust only research allocation using available backlog, not holdout PnL.
    Keep at least two of six slots for independent grammar exploration, and
    at least one per nonempty mutation lane when both have candidates.
    """
    positive=sum(c.get("origin")=="development_positive" for c in s["mutations"])
    failure=sum(c.get("origin")=="development_failure" for c in s["mutations"])
    if positive and failure:
        if positive>2*failure:p,f=3,1
        elif failure>2*positive:p,f=1,3
        else:p,f=2,2
    else:p,f=(3,0) if positive else (0,3) if failure else (0,0)
    p=min(positive,p);f=min(failure,f)
    # Give spare mutation slots to the other queue, within its maximum.
    if positive and failure:
        while p+f<4 and (p<min(positive,3) or f<min(failure,3)):
            if p<min(positive,3) and (positive-p>=failure-f or f>=min(failure,3)):p+=1
            else:f+=1
    return ["development_positive"]*p+["development_failure"]*f+[None]*(BUDGET-p-f)


def restore_peer_lineage(s):
    """Preserve provenance over rotation and descendants, including old states."""
    lineage=s.setdefault("peer_lineage",{})
    rows=list(s["event_active"].values())+s["recent"]
    for row in rows:
        r=row.get("recipe",{})
        if "transfer" in row and r.get("id") and r["id"] not in lineage:
            lineage[r["id"]]={"proof":row["transfer"],"direct":r.get("origin")=="peer_development"}
    recipes=[row.get("recipe",{}) for row in rows]+list(s["event_waiting"].values())+s["mutations"]
    for _ in range(len(recipes)+1):
        changed=False
        for r in recipes:
            rid=r.get("id")
            if not rid or rid in lineage:continue
            parent=lineage.get(r.get("parent"))
            if parent or r.get("origin")=="peer_development":
                lineage[rid]={"proof":parent.get("proof",{}) if parent else {},"direct":False}
                changed=True
        if not changed:break
    return lineage

def peer_feedback_frontier(s,limit=12):
    """Only locally matured direct transfers; keep full compact state receipts."""
    rows=[v for _,v in sorted(s.get("peer_feedback",{}).items())]
    if not rows:return []
    start=(s["cycle"]*limit)%len(rows)
    return (rows[start:]+rows[:start])[:limit]

def remember_development(s,rid,group,results):
    """Keep compact local fingerprints of measured outcomes, not foreign alpha.

    Reopening a waiting candidate with an unchanged outcome must not count as
    another measured success/failure or enqueue the same mutation family.
    Missing/immature data is never a measured failure.
    """
    if results["status"]=="INSUFFICIENT":return "INSUFFICIENT"
    fingerprint=key(VERSION,rid,group)
    memory=s.setdefault("measured_development_memory",{})
    previous=memory.get(rid)
    if previous and previous["fingerprint"]==fingerprint:
        return "UNCHANGED_MEASURED_EVIDENCE"
    if previous and results["paired_windows"]<=previous["paired_windows"]:
        # A revision/reset is recorded, not treated as fresh evidence.
        return "REVISED_OR_NONINCREASING_EVIDENCE"
    memory[rid]={"fingerprint":fingerprint,"paired_windows":results["paired_windows"],
                 "status":results["status"]}
    return "NEW_MEASURED_EVIDENCE"


def evaluate(state,*unused,peer_candidates=()):
    s=init(state);s["cycle"]+=1;receipts=[]
    lineage=restore_peer_lineage(s)
    refill_mutations(s)
    # Keep active candidates through 45 research cycles, then rotate without
    # losing any observed outcome. A failure may create alternatives; sparse
    # evidence is not a failure. Only independent development issuers tune.
    for rid,v in list(s["event_active"].items()):
        if s["cycle"]-v["created_cycle"]<45:continue
        name="fundamental:discovery:"+rid
        r=v["recipe"]
        group=state.get("fundamental_shock_outcomes",{}).get(name,{}).get(str(r["horizon"]),{}).get("development",{})
        n=group.get("paired",0)
        side="up" if r["direction"]>0 else "down"
        enough=n>=30 and len(group.get("days",{}))>=20 and len(group.get("issuers",{}))>=8
        uplift=(group.get("paired_"+side,0)-group.get("peer_"+side,0.))/n if n else None
        failed=enough and uplift<=0
        results={"paired_windows":n,"distinct_days":len(group.get("days",{})),"distinct_issuers":len(group.get("issuers",{})),
                 "shock_rate_uplift":uplift,"status":"NO_PASS" if failed else "POSITIVE_EXPLORATORY" if enough else "INSUFFICIENT"}
        status="DEVELOPMENT_NO_PASS" if failed else "WAITING_OR_INDEPENDENT_EVIDENCE"
        memory_status=remember_development(s,rid,group,results)
        if memory_status=="NEW_MEASURED_EVIDENCE":
            origin="development_failure" if failed else "development_positive"
            count(s,"development_no_pass" if failed else "development_positive")
            kinds=("reverse","horizon","method","relax","tighten","drop","family") if failed else ("horizon","relax","tighten","method","drop","mode","add")
            token=rid+":"+origin
            backlog=s["deferred_mutations"]
            backlog.setdefault(token,{"recipe":r,"origin":origin,"kinds":list(kinds)})
            refill_mutations(s)
        if not failed:s["event_waiting"][rid]=r
        evidence={"status":status,"recipe":r,"observed_matches":v["observations"],"development_results":results,
                  "development_memory":memory_status}
        origin_trace=lineage.get(rid)
        if origin_trace:
            evidence["peer_lineage"]=True
            proof=origin_trace["proof"]
            if proof:evidence["transfer"]=proof
            if (enough and origin_trace["direct"] and proof.get("source_rule") and proof.get("peer")
                    and not str(proof.get("transform","")).startswith("feedback_")):
                # Freeze first mature local development feedback. Do not copy
                # local results back as if they were observations on the source market.
                feedback=s.setdefault("peer_feedback",{})
                if rid not in feedback:
                    feedback[rid]={"recipe":r,"source_rule":proof["source_rule"],"source_peer":proof["peer"],
                        "development_results":results,"research_only":True,"trade_authorized":False}
                    count(s,"peer_feedback_recorded")
        receipts.append(evidence);s["recent"]=(s["recent"]+[evidence])[-24:];del s["event_active"][rid]
    # Keep local discovery/mutation budget and reserve at least two grammar slots.
    # A peer design consumes one otherwise independent slot, never a settlement.
    pending=s.setdefault("peer_pending",{})
    queued={r["id"] for r in s["mutations"]}
    for rid in list(pending):
        proof=pending[rid].get("proof",{})
        feedback=str(proof.get("transform","")).startswith("feedback_")
        if rid in s["seen"] or rid in queued or (feedback and (proof.get("source_rule") not in s["seen"] or proof.get("source_rule") in lineage)):del pending[rid]
    deferred=0
    for item in peer_candidates:
        rid=item["recipe"]["id"]
        proof=item.get("proof",{})
        if str(proof.get("transform","")).startswith("feedback_") and (proof.get("source_rule") not in s["seen"] or proof.get("source_rule") in lineage):
            continue # only a locally originated rule may receive one feedback hop
        if rid in s["seen"] or rid in queued or rid in pending:continue
        if len(pending)>=128:deferred+=1;continue
        pending[rid]=item
    plan=admission_plan(s)
    if pending and plan.count(None)>2:
        plan[plan.index(None)]="peer_development"
    s["peer_learning"]={"pending":len(pending),"deferred_capacity":deferred,"admitted":0,
                        "research_only":True,"trade_authorized":False}
    s["last_admission_plan"]={"positive":plan.count("development_positive"),
        "failure":plan.count("development_failure"),"independent":plan.count(None),
        "basis":"mutation_backlog_with_bounded_peer_design","peer":plan.count("peer_development"),"admitted":0}
    reserve_waiting=bool(s["event_waiting"] and s["cycle"]%3==0)
    for preferred in plan:
        if len(s["seen"])>=MAX_SEEN or len(s["event_active"])>=MAX_ACTIVE-int(reserve_waiting):break
        transfer=None
        if preferred=="peer_development":
            while pending:
                rid=next(iter(pending));item=pending.pop(rid)
                if rid not in s["seen"]:
                    transfer=item["proof"];r=item["recipe"];break
        index=next((i for i,c in enumerate(s["mutations"]) if c.get("origin")==preferred),None) if preferred and preferred!="peer_development" else None
        if transfer is not None:pass
        elif index is not None:r=s["mutations"].pop(index)
        else:
            r=generated(s["cursor"]);s["cursor"]+=1
        if r["id"] in s["seen"]:continue
        s["seen"][r["id"]]=1;s["event_active"][r["id"]]={"recipe":r,"created_cycle":s["cycle"],"observations":0}
        s["last_admission_plan"]["admitted"]+=1
        evidence={"status":"GENERATED_AWAITING_FUNDAMENTAL_OBSERVATIONS","recipe":r}
        if transfer is not None:
            lineage[r["id"]]={"proof":transfer,"direct":True}
            s["event_active"][r["id"]]["transfer"]=transfer
            evidence["transfer"]=transfer
            s["peer_learning"]["admitted"]+=1
            count(s,"peer_design_admitted")
        elif r.get("parent") in lineage:
            lineage[r["id"]]={"proof":lineage[r["parent"]]["proof"],"direct":False}
            evidence["peer_lineage"]=True
        count(s,"event_generated");receipts.append(evidence)
    s["peer_learning"]["pending"]=len(pending)
    if s["event_waiting"] and len(s["event_active"])<MAX_ACTIVE and s["cycle"]%3==0:
        rid=next(iter(s["event_waiting"]));r=s["event_waiting"].pop(rid);s["event_active"][rid]={"recipe":r,"created_cycle":s["cycle"],"observations":0};count(s,"waiting_reopened")
        if lineage.get(rid,{}).get("proof"):s["event_active"][rid]["transfer"]=lineage[rid]["proof"]
    return receipts

def event_values(e,f,snapshot,all_events):
    # f is intentionally ignored: no price, volume, return, index, or technical
    # indicator may enter a fundamental hypothesis, even indirectly.
    m=snapshot.get("metrics",{});t=snapshot.get("structure",{})
    def val(k):return m.get(k,{}).get("value")
    def div(a,b):return a/b if finite(a) and finite(b) and b>0 else None
    x={"materiality":e.get("materiality"),"directional_change":e.get("directional_change"),
       "other_event_count":max(0,len({v["id"] for v in all_events if v.get("symbol")==e.get("symbol") and is_fundamental_event(v) and v.get("id")!=e.get("id")})),
       "float_ratio":div(t.get("floatShares"),t.get("sharesOutstanding")),"debt_equity":div(val("debt"),val("equity")),
       "operating_margin":div(val("operating_income"),val("revenue")),"net_margin":div(val("net_income"),val("revenue")),
       "ebitda_margin":div(val("ebitda"),val("revenue")),"fcf_margin":div(val("free_cash_flow"),val("revenue")),
       "cash_debt":div(val("cash"),val("debt")),"cash_equity":div(val("cash"),val("equity")),
       "return_on_equity":div(val("net_income"),val("equity")),"debt_ebitda":div(val("debt"),val("ebitda"))}
    for k in METRICS:
        y=m.get(k,{}).get("yoy");q=m.get(k,{}).get("qoq")
        x[k+"_yoy"]=y;x[k+"_qoq"]=q
        # Compare quarterly momentum against compounded annualized pace;
        # unavailable/invalid observations remain missing.
        x[k+"_growth_acceleration"]=q-((1+y)**.25-1) if finite(q) and finite(y) and y>=-1 else None
    return x

def event_matches(r,e,values):
    if not is_fundamental_event(e) or r["family"]!=e["family"] or r["tier"]!=e["tier"]:return False
    scores=[]
    for c in r["conditions"]:
        f=c["feature"];x=values.get(f);t=c["threshold"];m=c["method"]
        if f not in THRESHOLDS or m not in methods(f) or not finite(x) or not finite(t) or t<=0:return False
        scores.append(x/t if m=="above" else 2-x/t if m=="below" else -x/t if m=="negative" else abs(x)/t)
    if not scores:return True
    hits=[x>=1 for x in scores]
    return {"all":all(hits),"any":any(hits),"majority":sum(hits)>len(hits)/2,"mean_score":sum(scores)/len(scores)>=1}[r["mode"]]

def attach_event(state,e,f,p,events,today,snapshot_override=None):
    if not p.get("low_liquidity") or not is_fundamental_event(e):return []
    s=init(state);values=event_values(e,None,snapshot_override or {},events);matches=[]
    for rid,v in s["event_active"].items():
        r=v["recipe"]
        if event_matches(r,e,values):
            matches.append({"id":"discovery:"+rid,"horizon":r["horizon"],"direction":r["direction"]})
            v["observations"]+=1;count(s,"event_signal_observations")
    if matches:
        p.setdefault("fundamental_rules",[]).extend(matches)
        p["horizons"]=sorted(set(p["horizons"])|{r["horizon"] for r in matches})
    return matches

def observed_peer_designs(s,limit=12):
    """Bounded fair frontier of observed native designs, not settled alpha.

    Rotate the stable list by cycle to avoid exporting only frequent matches.
    Never re-export a received design or its derived peer mutation.
    """
    eligible=[]
    lineage=restore_peer_lineage(s)
    for rid,v in sorted(s["event_active"].items()):
        r=v.get("recipe",{})
        n=v.get("observations",0)
        if (type(n) is int and n>0 and r.get("lane")=="event" and
                rid not in lineage and "transfer" not in v and r.get("origin")!="peer_development"):
            eligible.append({"recipe":r,"observed_matches":n,
                             "status":"OBSERVED_DESIGN_OUTCOME_NOT_EVALUATED",
                             "research_only":True,"trade_authorized":False})
    if not eligible:return []
    start=(s["cycle"]*limit)%len(eligible)
    return (eligible[start:]+eligible[:start])[:limit]


def overview(state):
    s=init(state)
    # A resource cap or an unfinished/insufficient candidate is not exhaustion.
    status="CAPACITY_REVIEW_REQUIRED" if len(s["seen"])>=MAX_SEEN else "RESEARCH_IN_PROGRESS"
    return {"research_continuation":{"status":status,"all_combinations_exhausted":False,
            "on_verified_exhaustion_without_positive":"NEW_THRESHOLDS_CALCULATIONS_EVENTS_OR_SEPARATE_TECHNICAL_RESEARCH",
            "technical_entry_enabled":False},"version":VERSION,"research_scope":"FUNDAMENTAL_ONLY","cycle":s["cycle"],"counts":s["counts"],"frontier":s["cursor"],
        "active_price":0,"price_feature_count":0,"active_event":len(s["event_active"]),"forward_price":0,"event_waiting":len(s["event_waiting"]),
        "measured_development_recipes":len(s.get("measured_development_memory",{})),
        "mutation_queue":len(s["mutations"]),"deferred_mutation_parents":len(s.get("deferred_mutations",{})),
        "research_allocation":s.get("last_admission_plan"),"peer_learning":s.get("peer_learning"),"unique_recipes":len(s["seen"]),"event_feature_count":len(EVENT_FEATURES),
        "methods":list(METHODS),"combination_modes":list(MODES),"recent":s["recent"],
        "observed_peer_designs":observed_peer_designs(s),"peer_feedback_frontier":peer_feedback_frontier(s),
        "peer_feedback_total":len(s.get("peer_feedback",{})),"peer_lineage_total":len(s.get("peer_lineage",{})),"trade_authorized":False}
