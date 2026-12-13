"""Prospectively registered exit research; no entry signal or execution authorization."""
from fsi_engine import valid, finite, cohort, COSTS

VERSION="FSI_EXIT_1"
MAX_HOLD=20
# Every policy is frozen at registration. Daily close triggers fill at next
# session's open, never at the triggering close or an assumed intraday level.
POLICIES=tuple(
    [{"id":f"time_{h}","kind":"time","h":h} for h in (1,3,5,10,20)]
    +[{"id":f"bracket_{t}_{s}","kind":"bracket","target":t,"stop":s} for t in (300,600,1000) for s in (200,400)]
    +[{"id":f"trail_{t}","kind":"trail","trail":t,"activation":t} for t in (200,400,600)]
    +[{"id":"no_followthrough_3","kind":"followthrough","h":3},
      {"id":"fundamental_reversal","kind":"fundamental"},
      {"id":"fundamental_or_trail_400","kind":"fundamental_trail","trail":400,"activation":400}]
)

# Append-only research: earlier event registrations keep their exact policies.
# New variants use separate descriptive groups and do not compete in the
# legacy selector whose family-level coverage predates these policies.
LEGACY_POLICY_IDS=frozenset(r["id"] for r in POLICIES)
POLICIES=POLICIES+(
    {"id":"no_followthrough_5","kind":"followthrough","h":5},
    {"id":"recovery_after_adverse_200","kind":"recovery","adverse":200},
    {"id":"decay_target_600_300_100","kind":"decay_target","stop":400},
    {"id":"fundamental_or_no_followthrough_5","kind":"fundamental_followthrough","h":5},
)
# Each new policy is frozen at first registration, never backfilled.
JOINT_POLICIES=(
    {"id":"fundamental_or_bracket_600_200","kind":"fundamental_bracket","target":600,"stop":200},
    {"id":"fundamental_or_bracket_300_200","kind":"fundamental_bracket","target":300,"stop":200},
    {"id":"fundamental_or_trail_200","kind":"fundamental_trail","trail":200,"activation":200},
    {"id":"fundamental_or_recovery_400","kind":"fundamental_recovery","adverse":400},
    {"id":"fundamental_or_decay_target","kind":"fundamental_decay","stop":400},
    {"id":"fundamental_or_no_followthrough_10","kind":"fundamental_followthrough","h":10},
)
POLICIES=POLICIES+JOINT_POLICIES
CHALLENGER_IDS=frozenset(r["id"] for r in POLICIES)-LEGACY_POLICY_IDS

def register(p):
    if p.get("fundamental_scope") and not p.get("exit_research"):
        # Broad fundamental-event scope is descriptive and separated from the
        # original low-liquidity/ownership population.
        scope="legacy_population" if p.get("low_liquidity") or p.get("ownership_scope") else "marketwide"
        p["exit_research"]={"version":VERSION,"policies":[dict(r) for r in POLICIES],"adverse_events":[],"scope":scope}

def observe(p,e,observed,day):
    """Only live, subsequently observed signed financial changes can invalidate."""
    x=p.get("exit_research")
    if not x or e.get("symbol")!=p["symbol"] or e.get("tier")!="reported_snapshot":return
    if e.get("family")!="financial" or e.get("detail") not in ("revenue","net_income","operating_income","ebitda","cash","free_cash_flow","debt","equity"):return
    from fsi_engine import clock
    if clock(e["first_seen"])<=clock(p["registered"]) or clock(e["first_seen"])>clock(observed):return
    if day<=p["signal_day"]:return
    move=e.get("directional_change")
    if not finite(move) or abs(move)<.05:return
    # Higher indebtedness is an adverse change; other measured directions are
    # exploratory interpretations, not a causal statement about market value.
    polarity=(1 if move>0 else -1)*(-1 if e["detail"]=="debt" else 1)
    if any(v["id"]==e["id"] for v in x["adverse_events"]):return
    x["adverse_events"].append({"id":e["id"],"observed_day":day,"polarity":polarity,"detail":e["detail"]})

def simulate(policy,rows,market,days,direction,adverse_events=()):
    if len(days)!=MAX_HOLD or not all(valid(rows.get(d)) and valid(market.get(d)) and rows[d][4]>0 for d in days):return None
    start=rows[days[0]][0]; bench=market[days[0]][0]
    peak=0.; trough=0.; signal=None
    for j,d in enumerate(days):
        # An event detected after the first entry day is actionable at the
        # first later session open. No retrospective news or amended clock.
        adverse=any(v["polarity"]==-direction and days[0]<=v["observed_day"]<d for v in adverse_events)
        if j and (signal or (policy["kind"].startswith("fundamental") and adverse)):
            px=rows[d][0]; m=market[d][0]
            reason=signal or "FUNDAMENTAL_REVERSAL"
            break
        ret=direction*(rows[d][3]/start-1)*10000
        peak=max(peak,ret);trough=min(trough,ret)
        kind=policy["kind"]
        if kind=="time" and j+1==policy["h"]:
            px=rows[d][3];m=market[d][3];reason="FIXED_TIME";break
        if j==MAX_HOLD-1:
            px=rows[d][3];m=market[d][3];reason="TIME_CAP";break
        if kind in ("bracket","fundamental_bracket"):
            if ret<=-policy["stop"]:signal="STOP"
            elif ret>=policy["target"]:signal="TARGET"
        if kind in ("trail","fundamental_trail") and peak>=policy["activation"] and peak-ret>=policy["trail"]:signal="TRAIL"
        if kind in ("followthrough","fundamental_followthrough") and j+1==policy["h"] and ret<=0:signal="NO_FOLLOWTHROUGH"
        if kind in ("recovery","fundamental_recovery") and trough<=-policy["adverse"] and ret>=0:signal="RECOVERY"
        if kind in ("decay_target","fundamental_decay"):
            target=600 if j+1<5 else 300 if j+1<10 else 100
            if ret<=-policy["stop"]:signal="STOP"
            elif ret>=target:signal="DECAY_TARGET"
    gross=direction*(px/start-1)*10000
    excess=gross-direction*(m/bench-1)*10000
    return {"exit":d,"sessions":j+1,"reason":reason,"gross_bps":round(gross,3),"excess_bps":round(excess,3),
            "max_favorable_close_bps":round(max(peak,gross),3),"max_adverse_close_bps":round(min(trough,gross),3)}

def _record(group,outcome,baseline):
    group["n"]=group.get("n",0)+1
    for k,v in (("gross",outcome["gross_bps"]),("excess",outcome["excess_bps"]),("delta_vs_time20",outcome["gross_bps"]-baseline["gross_bps"]),
                ("mae",outcome["max_adverse_close_bps"]),("mfe",outcome["max_favorable_close_bps"]),("sessions",outcome["sessions"])):
        group[k]=round(group.get(k,0.)+v,3)
    group["wins70"]=group.get("wins70",0)+int(outcome["gross_bps"]>70)
    reasons=group.setdefault("reasons",{});reason=outcome["reason"];reasons[reason]=reasons.get(reason,0)+1

def settle(state,p,rows,market,days,block):
    x=p.get("exit_research")
    if not x or x["version"]!=VERSION:return None
    out={"version":VERSION,"status":"WAITING_DATA","policies":[],"scope":x.get("scope","legacy_population")}
    scope=x.get("scope","legacy_population")
    book=state.setdefault("exit_research_marketwide" if scope=="marketwide" else "exit_research",{"version":VERSION,"groups":{},"measured":0,"missing":0})
    for direction in (1,-1):
        baseline=simulate({"kind":"time","h":20},rows,market,days,direction)
        if baseline is None:
            book["missing"]+=1;continue
        book["measured"]+=1;out["status"]="MEASURED_RESEARCH_ONLY"
        family=f'{p["tier"]}:{p["family"]}:D{direction}'
        coverage=book.setdefault("coverage",{}).setdefault(family,{}).setdefault(cohort(p["symbol"]),{"days":{},"issuers":{}})
        coverage["days"][days[0]]=1
        counts=coverage["issuers"];counts[p["symbol"]]=counts.get(p["symbol"],0)+1
        for policy in x["policies"]:
            result=simulate(policy,rows,market,days,direction,x["adverse_events"])
            if result is None:continue
            tag=f'{p["tier"]}:{p["family"]}:D{direction}:{policy["id"]}'
            group=book["groups"].setdefault(tag,{}).setdefault(cohort(p["symbol"]),{"total":{},"recent_blocks":{},"archived_blocks":0})
            _record(group["total"],result,baseline)
            b=group["recent_blocks"].setdefault(block,{})
            _record(b,result,baseline)
            # Keep 12 recent month blocks per policy; individual realized
            # results remain in immutable event receipts and Git history.
            for old in sorted(group["recent_blocks"])[:-12]:
                del group["recent_blocks"][old];group["archived_blocks"]+=1
            out["policies"].append({"id":policy["id"],"direction":direction,**result})
    return out

def overview(state, *, marketwide=False):
    book=state.get("exit_research_marketwide" if marketwide else "exit_research",{})
    groups={}
    for tag,parts in book.get("groups",{}).items():
        groups[tag]={}
        for split,g in parts.items():
            t=g["total"];n=t["n"]
            groups[tag][split]={"observations":n,"net_bps_by_cost":{str(c):round(t["gross"]/n-c,2) for c in COSTS},
                "excess_bps_by_cost":{str(c):round(t["excess"]/n-c,2) for c in COSTS},
                "mean_improvement_vs_time20_bps":round(t["delta_vs_time20"]/n,2),"mean_adverse_close_bps":round(t["mae"]/n,2),
                "mean_favorable_close_bps":round(t["mfe"]/n,2),"mean_sessions":round(t["sessions"]/n,2),
                # Session count includes exit session for open exits. Not portfolio
                # exposure, annualized return, or actual cash availability.
                "net_bps_per_event_session_by_cost":{str(c):round((t["gross"]-n*c)/t["sessions"],3) for c in COSTS} if t["sessions"]>0 else {},
                "excess_bps_per_event_session_by_cost":{str(c):round((t["excess"]-n*c)/t["sessions"],3) for c in COSTS} if t["sessions"]>0 else {},
                "mean_sessions_saved_vs_time20":round(MAX_HOLD-t["sessions"]/n,3),
                "win_fraction_70bps":round(t["wins70"]/n,4),"reasons":t["reasons"],"recent_blocks":g["recent_blocks"],
                "archived_blocks":g["archived_blocks"],"status":"EXPLORATORY_ONLY"}
    # Only development ranks policies. Holdout checks the selected policy
    # and never chooses a replacement. A positive screen remains exploratory.
    candidates={}
    for family,parts in (() if marketwide else book.get("coverage",{}).items()):
        def enough(split,marks,days,issuers):
            v=parts.get(split,{}); counts=v.get("issuers",{});n=sum(counts.values())
            return n>=marks and len(v.get("days",{}))>=days and len(counts)>=issuers and max(counts.values())/n<=.30
        if not enough("development",30,20,8):continue
        options=[]
        for tag,parts2 in groups.items():
            if not tag.startswith(family+":") or tag.rsplit(":",1)[-1] not in LEGACY_POLICY_IDS:continue
            d=parts2.get("development",{})
            if d.get("net_bps_by_cost",{}).get("70",0)>0 and d.get("excess_bps_by_cost",{}).get("70",0)>0 and d.get("mean_improvement_vs_time20_bps",0)>0:
                options.append((d["mean_improvement_vs_time20_bps"],tag))
        if not options:continue
        _,tag=max(options)
        h=groups[tag].get("issuer_holdout",{})
        status="WAITING_INDEPENDENT_EVIDENCE"
        if enough("issuer_holdout",18,12,5) and h:
            status="INDEPENDENT_POSITIVE_EXPLORATORY" if h["mean_improvement_vs_time20_bps"]>0 and h["net_bps_by_cost"]["70"]>0 and h["excess_bps_by_cost"]["70"]>0 else "INDEPENDENT_NO_PASS"
        candidates[family]={"policy":tag,"status":status}
    return {"version":VERSION,"marketwide_exploration":overview(state,marketwide=True) if not marketwide else None,"development_selected":candidates,"pending_events":sum(bool(p.get("exit_research")) for p in state.get("pending",{}).values()),"policy_count":len(POLICIES),"policies":list(POLICIES),"new_dynamic_challengers":sorted(CHALLENGER_IDS),"challenger_selection":"DESCRIPTIVE_ONLY_NEW_REGISTRATIONS","measured_direction_windows":book.get("measured",0),
            "missing_direction_windows":book.get("missing",0),"groups":groups,"trade_authorized":False}
