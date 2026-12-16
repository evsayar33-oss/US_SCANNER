"""Bounded daily US research with a separate durable state and explicit gaps."""
from datetime import datetime, timezone, timedelta, date
from pathlib import Path
from collections import Counter
from statistics import median
from zoneinfo import ZoneInfo
import argparse, json, math, os, time

from universe import refresh
from sec_source import SEC,collect as collect_sec
from fsi_engine import *
from fsi_validation import POLICY
from scripts.fsi_checkpoint import require_capacity
import fsi_focus as focus
import fsi_ownership as ownership
import fsi_synthesis as synthesis
import fsi_breadth as breadth
from fsi_exit import observe as observe_exit, overview as exit_overview
from fsi_discovery import evaluate as discover, attach_event as discovery_event, overview as discovery_overview
from fsi_sources import daily, snapshot, snapshot_events, news_events, gdelt_news

TR=ZoneInfo("America/New_York")
BATCH=80
FUND_BATCH=12
MAX_STATE=30_000_000

def iso(t):return t.isoformat()

def fresh_state(today):
    return {"version":VERSION,"anchor":today,"cursor":0,"fund_cursor":0,"historical":{},"historical_stats":{},
            "snapshots":{},"event_seen":{},"pending":{},"forward_stats":{},"control_stats":{},"last_shock_day":{},
            "coverage":{},"source_status":{}}

def sessions_for(now,anchor):
    import exchange_calendars as xc
    cal=xc.get_calendar("XNYS")
    start=min(date.fromisoformat(anchor)-timedelta(days=850),now.date()-timedelta(days=850))
    ss=cal.sessions_in_range(start,now.astimezone(TR).date())
    # Exclude today's bar even after close to avoid incomplete provider corrections.
    return [x.date().isoformat() for x in ss if x.date()<now.astimezone(TR).date()]

def rotate(names,cursor,n):
    return [names[(cursor+i)%len(names)] for i in range(min(n,len(names)))]

def persist(path,obj):
    raw=json.dumps(obj,sort_keys=True,allow_nan=False,separators=(",",":"))
    if path.name == "state.json":require_capacity(len(raw.encode())+1, path.parent)
    elif len(raw.encode())>MAX_STATE:raise ValueError("FSI_REPORT_CAPACITY: checkpoint preserved; no evidence silently deleted")
    tmp=path.with_suffix(".tmp");tmp.write_text(raw+"\n");tmp.replace(path)

def recent_prices(symbols):
    return daily(symbols,days=150)


def price_receipt(rows, session, evidence=None):
    """Classify exact-session coverage without changing admitted price rows."""
    accepted=valid(rows.get(session))
    latest=max((day for day,bar in rows.items() if day<=session and valid(bar)),default=None)
    status=("VERIFIED" if accepted else "TARGET_INVALID" if session in rows or (evidence or {}).get("target_present")
            else "TARGET_MISSING" if rows else "EMPTY")
    return {"status":status,"latest_valid_session":latest}


def run_cycle(state,names,now,sessions,price_loader=daily,snapshot_loader=snapshot,news_loader=news_events,disclosures=(),fallback_loader=gdelt_news,clock_now=lambda:datetime.now(timezone.utc),
              breadth_loader=None, breadth_universe=None, fund_plan=None, ownership_external=(), ownership_extra=None, peer_candidates=()):
    today=now.astimezone(TR).date().isoformat()
    retire_legacy_pending(state)
    anchor=state["anchor"]; cutoff=(date.fromisoformat(anchor)-timedelta(days=1)).isoformat()
    start=(date.fromisoformat(anchor)-timedelta(days=730)).isoformat()
    split=(date.fromisoformat(anchor)-timedelta(days=180)).isoformat()
    selected=rotate(names,state["cursor"],BATCH)
    focus_names=names if breadth_universe is None else breadth_universe
    fund_plan=focus.plan(state,focus_names,sessions[-1] if sessions else None,FUND_BATCH) if fund_plan is None else fund_plan
    own_extra=ownership.extra_targets(state,focus_names,set(fund_plan["symbols"]),now) if ownership_extra is None else ownership_extra
    fund=list(dict.fromkeys(fund_plan["symbols"]+own_extra))
    event_symbols=[e["symbol"] for e in disclosures if e["symbol"] in names]
    # Fair base rotation plus a bounded queue for due observations and their controls.
    pending=[p for p in state["pending"].values() if not p.get("ownership_scope")]
    pending.sort(key=lambda p:p["signal_day"])
    due=[]
    for p in pending:
        for s in [p["symbol"],*p.get("controls",[])]:
            if s not in due and s not in selected and s not in fund:due.append(s)
    extra=list(dict.fromkeys(event_symbols+due))[:24]
    asked=list(dict.fromkeys(selected+fund+extra))
    asked+=ownership.due_targets(state,asked)
    errors=Counter()
    d=sessions[-1] if sessions else None
    raw_evidence={}
    batch_error=None
    targets=asked+[INDEX,"SPY","QQQ","^VIX","DX-Y.NYB","GC=F","CL=F"]
    try:
        series=(daily(targets, diagnostic_session=d, evidence=raw_evidence) if price_loader is daily
                else price_loader(targets))
    except Exception as exc:
        series={};batch_error=type(exc).__name__;errors["price_"+batch_error]+=1
    market=series.get(INDEX,{})
    benchmark_attempts=[{"status":"ERROR","error_type":batch_error} if batch_error
                        else price_receipt(market,d,raw_evidence.get(INDEX))] if d else []
    benchmark_recovery="NOT_NEEDED"
    # A failed batch index request must not freeze the research frontier.
    # Retry the identical benchmark in isolation; never mix benchmark identities.
    if d and not valid(market.get(d)):
        benchmark_recovery="UNAVAILABLE"
        for attempt in range(2):
            try:
                # Keep the existing two-attempt budget. The second native
                # attempt uses the same instrument's explicit session history.
                retry_evidence={}
                if attempt==1 and price_loader is daily:
                    from fsi_sources import benchmark_history
                    candidate=benchmark_history(d,evidence=retry_evidence)
                elif price_loader is daily:
                    raw={}
                    candidate=daily([INDEX],diagnostic_session=d,evidence=raw).get(INDEX,{})
                    retry_evidence=raw.get(INDEX,{})
                else:
                    candidate=price_loader([INDEX]).get(INDEX,{})
                benchmark_attempts.append(price_receipt(candidate,d,retry_evidence))
                if valid(candidate.get(d)):
                    series[INDEX]=market=candidate
                    benchmark_recovery="RECOVERED"
                    break
            except Exception as exc:
                errors["benchmark_retry_"+type(exc).__name__]+=1
                benchmark_attempts.append({"status":"ERROR","error_type":type(exc).__name__})
        if benchmark_recovery=="UNAVAILABLE":errors["benchmark_missing_after_retry"]+=1
    market_ready=bool(d and valid(market.get(d)))
    macro={}
    if len(sessions)>1:
        prev=sessions[-2]
        for sym in ("SPY","QQQ","^VIX","DX-Y.NYB","GC=F","CL=F"):
            a,b=series.get(sym,{}).get(prev),series.get(sym,{}).get(d)
            if valid(a) and valid(b):macro[sym]=round(10000*(b[3]/a[3]-1),2)
    available={s for s in asked if d and valid(series.get(s,{}).get(d))}
    core_receipts=[{"status":"ERROR","latest_valid_session":None} if batch_error
                   else price_receipt(series.get(s,{}),d,raw_evidence.get(s)) for s in asked] if d else []
    price_diagnostics={"benchmark_attempts":benchmark_attempts,
                       "core_status_counts":dict(Counter(row["status"] for row in core_receipts)),
                       "core_latest_valid_session":max((row["latest_valid_session"] for row in core_receipts
                                                       if row["latest_valid_session"]),default=None)}
    f_latest={s:f for s in available if (f:=features(series[s],market,sessions,len(sessions)-1))}
    # Same-run cross-sectional percentile, not actual order-book depth or whole-market percentile.
    def cut(values):
        v=sorted(values)
        return v[max(0,math.ceil(len(v)*.35)-1)] if len(v)>=12 else None
    threshold=cut([v["turnover"] for s,v in f_latest.items() if s in selected])
    low={s for s,v in f_latest.items() if threshold is not None and v["turnover"]<=threshold}
    coverage=state["coverage"]
    for s in asked:
        item=coverage.setdefault(s,{})
        item["checked"]=today
        if d:item["price_attempt_session"]=d
        if s in available:item["last_price"]=d
    # Historical archive bounds are fixed at inception. Each issuer enters once;
    # same cohort cutoff is computed with prior volumes only.
    todo=[s for s in selected if s not in state["historical"] and s in series]
    complete=0
    discovery_receipts=discover(state,peer_candidates=peer_candidates)
    if market_ready:
        cutoffs={}
        for i,day in enumerate(sessions):
            if i<61:continue
            vals=[]
            for s in selected:
                rows=series.get(s,{})
                hist=[rows[x] for x in sessions[i-60:i] if valid(rows.get(x))]
                if len(hist)>=48:vals.append(median(r[3]*r[4] for r in hist))
            c=cut([x for x in vals if x>0])
            if c is not None:cutoffs[day]=c
        for s in todo:
            rows=series[s]
            expected=[x for x in sessions if start<=x<=cutoff]
            usable=sum(valid(rows.get(x)) and valid(market.get(x)) for x in expected)
            if not expected or usable/len(expected)<.8:continue
            counts=historical_scan(s,rows,market,sessions,start,cutoff,split,state["historical_stats"],cutoffs,measure_rules=False)
            if not counts["valid_days"]:
                state["historical"][s]={**counts,"status":"NO_LOW_LIQ_SAMPLE","coverage":round(usable/len(expected),3)}
            else:
                state["historical"][s]={**counts,"status":"MEASURED","coverage":round(usable/len(expected),3)}
            complete+=1
    if market_ready:
        state["cursor"]+=len(selected)
    # Capture financial reports and ownership changes prospectively, no historical publication inference.
    disclosures=[e for e in disclosures if is_fundamental_event(e)]
    events=[e for e in disclosures if clock(now)-clock(e["published_at"])<=timedelta(days=7)]; source=Counter()
    archive=state.setdefault("event_context_archive",{})
    for e in disclosures:
        if clock(now)-clock(e["published_at"])<=timedelta(days=45):
            archive.setdefault(key("context",e["symbol"],e["id"]),{"symbol":e["symbol"],"family":e["family"],"tier":e["tier"],
                "published_at":e["published_at"],"first_seen":e["first_seen"]})
    # Historical source input is separate from prospective registration. Its given first_seen
    # is not proof of this system observing it then; measure only archival associations.
    archived=state.setdefault("archival_event_seen",{})
    hist_events=[]
    for e in disclosures:
        sym=e["symbol"];eid=key("archival",sym,e["id"])
        if eid in archived or sym not in series:continue
        seen=clock(e.get("archival_observed_at",e["first_seen"])).astimezone(TR).date().isoformat()
        if (date.fromisoformat(today)-date.fromisoformat(seen)).days<35:continue
        ix=next((i for i,x in enumerate(sessions) if x>seen),None)
        if ix is None or ix+max(HORIZONS)>len(sessions) or ix==0:continue
        if not window(series[sym],market,sessions,ix,1):continue
        f=features(series[sym],market,sessions,ix-1) if ix>0 else None
        # No current-day liquidity classification is substituted for historical eligibility.
        refs=[v["turnover"] for q in selected if q in series and (v:=features(series[q],market,sessions,ix-1))]
        c=cut(refs)
        if f is None or c is None or f["turnover"]>c:continue
        marks=[]
        for h in HORIZONS:
            result=window(series[sym],market,sessions,ix,h)
            for direction in (1,-1):
                add(state.setdefault("archival_event_stats",{}),f"fundamental:{e['family']}:H{h}:D{direction}",cohort(sym),sym,sessions[ix],result,direction)
            marks.append({"horizon":h,"outcome":result})
        archived[eid]=True
        hist_events.append({"id":eid,"symbol":sym,"family":e["family"],"source_time":e.get("archival_observed_at",e["first_seen"]),"marks":marks,"status":"ARCHIVAL_ASSOCIATION_ONLY"})

    from urllib.error import HTTPError
    cooldown=state.get("news_fallback_cooldown_until")
    fallback_budget=0 if cooldown and clock(now)<clock(cooldown) else 2
    if not fallback_budget:source["news_fallback_cooldown"]+=1
    cycle_snapshots={}
    for s in fund:
        try:
            snap,ticker=snapshot_loader(s)
            cycle_snapshots[s]=snap
            if snap["metrics"] or any(v is not None for v in snap["structure"].values()):
                old=state["snapshots"].get(s)
                captured=clock_now().isoformat()
                events.extend(snapshot_events(s,old,snap,captured))
                # Retain last known fields across partial provider response.
                merged={"metrics":{**(old or {}).get("metrics",{}),**{k:v for k,v in snap["metrics"].items() if k not in (old or {}).get("metrics",{}) or v["period"]>=(old or {})["metrics"][k]["period"]}},
                        "structure":{**(old or {}).get("structure",{}),**{k:v for k,v in snap["structure"].items() if v is not None}},
                        "name":snap["name"] or (old or {}).get("name","")}
                state["snapshots"][s]=merged;source["snapshot_ok"]+=1
                coverage.setdefault(s,{})["last_fundamental"]=today
            else:source["snapshot_empty"]+=1
            leads=[]
            try:
                captured=clock_now().isoformat()
                leads=news_loader(s,ticker,snap["name"],captured);events.extend(leads);source["news_query_ok"]+=1
            except Exception as exc:errors["news_"+type(exc).__name__]+=1
            if not leads and fallback_budget and snap["name"]:
                fallback_budget-=1
                if fallback_budget==0:time.sleep(5)
                try:
                    events.extend(fallback_loader(s,snap["name"],clock_now().isoformat()));source["news_fallback_ok"]+=1
                except HTTPError as exc:
                    errors["news_fallback_HTTP_"+str(exc.code)]+=1
                    if exc.code in (403,429):
                        state["news_fallback_cooldown_until"]=iso(clock_now()+timedelta(hours=12))
                        fallback_budget=0
                except Exception as exc:errors["news_fallback_"+type(exc).__name__]+=1
        except Exception as exc:errors["fundamental_"+type(exc).__name__]+=1
    focus.record(state,fund_plan)
    state["source_status"]={"date":today,"errors":dict(errors),"counts":dict(source)}
    observed=clock_now()
    obs_day=observed.astimezone(TR).date().isoformat()
    # Never call a post-shock headline an antecedent; compare published time to
    # the START of the previous session conservatively, not the close.
    events=[e for e in events if is_fundamental_event(e)]
    # Feed only genuinely observed subsequent fundamental changes to existing
    # registered exit policies; no retrospective statement timing.
    for p in state["pending"].values():
        for e in events:
            observe_exit(p,e,observed,obs_day)
    registrations=[];event_by_symbol={}
    for e in sorted(events,key=lambda x:-(x.get("materiality") or 0)):
        if e["symbol"] not in names:continue
        s=e["symbol"];f=f_latest.get(s)
        try:
            if register(state,e,observed,obs_day,f,s in low if threshold is not None and f else None):
                eid=key(VERSION,s,e["id"]);p=state["pending"][eid]
                discovery_event(state,e,f,p,events,today,cycle_snapshots.get(s,{}))
                # nearest prior turnover from same selection; not known-event-free controls.
                if f:
                    peers=[q for q in selected if q!=s and q in f_latest and q not in {x["symbol"] for x in events}]
                    p["controls"]=sorted(peers,key=lambda q:abs(math.log(f_latest[q]["turnover"]/f["turnover"])))[:3]
                registrations.append({"id":eid,"symbol":s,"family":p["family"],"tier":p["tier"],"materiality":p["materiality"],
                                      "registered":p["registered"],"exit_research_version":p.get("exit_research",{}).get("version"),"exit_policy_ids":[r["id"] for r in p.get("exit_research",{}).get("policies",[])],"discovery_rule_ids":[r["id"] for r in p.get("fundamental_rules",[])],"attribution":"NOT_ESTABLISHED"})
            event_by_symbol.setdefault(s,[]).append(e)
            context_id=key("context",s,e["id"])
            archive.setdefault(context_id,{"symbol":s,"family":e["family"],"tier":e["tier"],
                "published_at":e["published_at"],"first_seen":e["first_seen"]})
        except (ValueError,TypeError,KeyError):errors["invalid_event"]+=1
    # Run after SEC/Yahoo fundamentals, and do not feed wide prices back into
    # their research, historical cohort, or pending-event settlement.
    wide_names=names if breadth_universe is None else breadth_universe
    if not market_ready or not asked or len(available)/len(asked)<breadth.MIN_READY:
        wide_series, wide, wide_status={}, [], "CORE_NOT_READY"
    else:
        wide_series, wide, wide_status=breadth.collect(wide_names,asked,coverage,d,breadth_loader)
    wide_verified={s for s in wide if valid(wide_series.get(s,{}).get(d))}
    for s in wide:
        item=coverage.setdefault(s,{})
        item["checked"]=today
        item["price_attempt_session"]=d
        if s in wide_verified:item["last_price"]=d
    if threshold is not None:
        wide_liquid={s:f for s in wide_verified
                     if (f:=features(wide_series[s],market,sessions,len(sessions)-1))}
        focus.observe(coverage,f_latest|wide_liquid,threshold,d)
    ownership_registrations=ownership.register_cycle(state,cycle_snapshots,ownership_external,events,f_latest,selected,observed,obs_day,own_extra)
    discovery_receipts.extend({"status":"OWNERSHIP_RESEARCH_REGISTERED",**r} for r in ownership_registrations)
    synthesis_registrations=synthesis.register_cycle(state,events,observed,obs_day,selected,f_latest)
    discovery_receipts.extend({"status":"MOTOR_SYNTHESIS_REGISTERED",**r} for r in synthesis_registrations)
    shocks=[]
    # Retrospective detection catches shocks between rotations, not just the latest day.
    for i in range(max(61,len(sessions)-20),len(sessions)):
        day=sessions[i]
        feats={s:f for s in selected if s in series and (f:=features(series[s],market,sessions,i))}
        c=cut([v["turnover"] for v in feats.values()])
        if c is None:continue
        wide_feats={s:f for s in wide if s in wide_series and
                    (f:=features(wide_series[s],market,sessions,i))}
        for s,f in (feats|wide_feats).items():
            if f["turnover"]>c or not shock(f):continue
            if state["last_shock_day"].get(s,"")>=day:continue
            state["last_shock_day"][s]=day
            midnight=datetime.combine(date.fromisoformat(day),datetime.min.time(),tzinfo=TR)
            candidates=[e for e in archive.values() if e["symbol"]==s and is_fundamental_event(e) and midnight-timedelta(days=14)<=clock(e["published_at"])<midnight]
            before={e["family"] for e in candidates if clock(e["first_seen"])<midnight}
            retrospective={e["family"] for e in candidates}
            shocks.append({"symbol":s,"session":day,"captured":iso(observed),"index_excess_bps":round(f["excess"]*10000,2),"z":round(f["z"],2),
                           "relative_turnover":round(f["turnover_ratio"],2),"prior_observed_families":sorted(before),
                           "retrospective_leads":sorted(retrospective-before),"status":"CANDIDATE_CONTEXT" if before or retrospective else "CAUSE_UNKNOWN",
                           "attribution":"NOT_ESTABLISHED"})
    for k,e in list(archive.items()):
        if observed-clock(e["first_seen"])>timedelta(days=45):del archive[k]
    settled=settle(state,series,market,sessions,today)
    # State growth: finalized event hashes only within a window far longer than
    # any adapter's seven-day event lookback; no active registration removed.
    for k,v in list(state["event_seen"].items()):
        if k not in state["pending"] and observed-clock(v)>timedelta(days=120):del state["event_seen"][k]
    # Archive old completed block summaries; immutable receipts preserve detailed outcomes.
    current_block=(date.fromisoformat(today)-date.fromisoformat(anchor)).days//30
    for field,archive in (("forward_stats","forward_archive"),("control_stats","control_archive")):
        arch=state.setdefault(archive,{})
        active_blocks={(date.fromisoformat(p["signal_day"])-date.fromisoformat(anchor)).days//30 for p in state["pending"].values()}
        for rid,parts in state[field].items():
            for block,item in list(parts.items()):
                n=int(block.split("_")[1])
                if n<current_block-4 and n not in active_blocks:
                    dest=arch.setdefault(rid,{})
                    if block in dest:raise ValueError("archived block reopened")
                    dest[block]=summary(item,block,control=field=="control_stats");del parts[block]
    for k,v in list(state.get("settled_windows",{}).items()):
        if (date.fromisoformat(today)-date.fromisoformat(v)).days>120:del state["settled_windows"][k]
    report_stats={};passing=[]
    forward={k:{**state.get("forward_archive",{}).get(k,{}),**{b:summary(v,b) for b,v in parts.items()}} for k,parts in state["forward_stats"].items() if k.startswith("fundamental:")}
    controls={k:{**state.get("control_archive",{}).get(k,{}),**{b:summary(v,b,control=True) for b,v in parts.items()}} for k,parts in state["control_stats"].items() if k.startswith("fundamental:")}
    forward_candidates=[]
    # Keep archived V1 summaries readable, but do not count their legacy gate as V2 evidence.
    awaiting=[];mixed=[]
    current_block=(date.fromisoformat(today)-date.fromisoformat(anchor)).days//30
    for rid,blocks in forward.items():
        passed=[b for b,v in blocks.items() if int(b.split("_")[1])<=current_block-2 and
                v.get("policy")==POLICY and v["status"]=="BROAD_SAMPLE_POSITIVE_SCREEN_ONLY" and controls.get(rid,{}).get(b,{}).get("policy")==POLICY and controls.get(rid,{}).get(b,{}).get("status")=="BROAD_SAMPLE_POSITIVE_SCREEN_ONLY"]
        # Require three mature blocks not selected from a longer sequence of losing blocks.
        measured=[v for b,v in blocks.items() if int(b.split("_")[1])<=current_block-2 and v.get("policy")==POLICY and v["status"]!="INSUFFICIENT"]
        issuers=state.get("forward_breadth",{}).get(rid,{})
        total=sum(issuers.values())
        if len(passed)>=3 and len(passed)==len(measured) and len(issuers)>=12 and total and max(issuers.values())/total<=.25:forward_candidates.append(rid)
    # Keep full aggregate evidence in state, display only top-level coverage in latest.
    report={"discovery":discovery_overview(state),"exit_research":exit_overview(state),"evaluation_policy":POLICY,"pbo_dsr":{"status":"LEGACY_TECHNICAL_RETIRED"},"ml":{"status":"LEGACY_MIXED_FEATURES_RETIRED"},"screen_waiting_for_evidence":awaiting,"screen_mixed_or_failed_holdout":mixed,"price_forward_rules_active":0,"schema":VERSION,"asof":iso(observed),"universe_candidates":len(names),"asked":len(asked)+len(wide),"price_fresh":len(available)+len(wide_verified),
            "price_coverage":{"session":d,"core_requested":len(asked),"core_verified":len(available),
                              "wider_requested":len(wide),"wider_verified":len(wide_verified),
                              "wider_status":wide_status,"wider_cap":breadth.BATCH*breadth.BATCHES,
                              "session_unique_requested":sum(bool(d and (coverage.get(s,{}).get("price_attempt_session")==d or
                                    coverage.get(s,{}).get("last_price")==d)) for s in names),
                              "session_unique_verified":sum(bool(d and coverage.get(s,{}).get("last_price")==d) for s in names)},
            "fundamental_focus":focus.report(state,focus_names,d,fund_plan),
            "ownership_research":{**ownership.overview(state),"extra_targets":own_extra},
            "motor_synthesis":synthesis.overview(state),
            "price_diagnostics":price_diagnostics,"last_completed_session":d,"benchmark_ready":market_ready,"benchmark_recovery":benchmark_recovery,"macro_market_proxy_bps":macro,"low_liquidity_proxy_count":len(low),"cross_section_reference_count":sum(s in f_latest for s in selected),
            "historical_issuers":len(state["historical"]),"historical_waiting":len(names)-len(state["historical"]),"new_historical_issuers":complete,"historical_shocks":sum(x["shocks"] for x in state["historical"].values()),
            "historical_nonshocks":sum(x["nonshocks"] for x in state["historical"].values()),"historical_catalog":[],
            "all_market_screen_candidates":passing,"forward_repeated_candidates_research_only":forward_candidates,"historical_results":report_stats,"forward_results":forward,"matched_control_results":controls,"archival_event_results":{k:{b:summary(v) for b,v in parts.items()} for k,parts in state.get("archival_event_stats",{}).items() if k.startswith("fundamental:")},
            "fundamental_shock_outcomes":state.get("fundamental_shock_outcomes",{}),"retired_pending_count":len(state.get("retired_pending",{})),"pending":len(state["pending"]),"source_counts":dict(source),"source_errors":dict(errors),"fundamental_ever":sum("last_fundamental" in x for x in coverage.values()),
            "price_ever":sum("last_price" in x for x in coverage.values()),"status":"PARTIAL_OR_STALE" if not market_ready or len(available)<.75*len(asked) else "PRICE_COHORT_READY",
            "sec_observed_events":len(disclosures),"shocks":shocks,
            "research_scope":"FUNDAMENTAL_ONLY","research_only":True,"trade_authorized":False,"causality_proven":False}
    return report,{"schema":VERSION,"asof":iso(observed),"registrations":registrations,"ownership_registrations":ownership_registrations,"motor_synthesis_registrations":synthesis_registrations,"settled":settled,"shocks":shocks,"archival_events":hist_events,"discovery":discovery_receipts}

def main():
    p=argparse.ArgumentParser();p.add_argument("--dir",default="out/fsi");a=p.parse_args()
    now=datetime.now(timezone.utc);today=now.astimezone(TR).date().isoformat()
    out=Path(a.dir);out.mkdir(parents=True,exist_ok=True);sp=out/"state.json"
    state=json.loads(sp.read_text()) if sp.exists() else fresh_state(today)
    if state["version"]!=VERSION:raise ValueError("FSI schema mismatch")
    from fsi_peer_learning import collect as peer_collect
    peer_candidates,peer_status=peer_collect("bist_scanner",now)
    members,universe_status=refresh(state,now)
    # Stable ordered ring: membership changes append new listings and leave former symbols with
    # explicit missing observations; no claim of historical survivorship-free universe.
    ring=state.setdefault("universe_ring",[])
    if not ring:
        ring.extend(sorted(members,key=lambda s:key("rotation",s)))
    else:
        ring.extend(sorted(set(members)-set(ring),key=lambda s:key("rotation",s)))
    sec=SEC()
    current=[s for s in ring if s in members]
    sessions=sessions_for(now,state["anchor"])
    session=sessions[-1] if sessions else None
    fund_plan=focus.plan(state,current,session,FUND_BATCH)
    own_extra=ownership.extra_targets(state,current,set(fund_plan["symbols"]),now)
    events,sec_ok,status,errors,index_status=collect_sec(sec,state,members,fund_plan["symbols"]+own_extra,now,
        priority_pool=focus.pool(state,current,session)|set(fund_plan["pending"]))
    from fsi_ownership_source import collect as collect_ownership_sec
    ownership_external,ownership_status=collect_ownership_sec(sec,state,events,datetime.now(timezone.utc)) if not sec.blocked else ([],{"status":"CORE_DENIED_OR_INDEX_COOLDOWN"})
    # Freeze per-symbol issuer identity once. Class-name stripping is a proxy
    # when CIK is unavailable, and is retained for comparability.
    import re
    groups=state.setdefault("issuer_groups",{})
    for sym in ring:
        name=members.get(sym,{}).get("name","").lower()
        name=re.split(r"\b(?:class [a-z0-9]+|common stock|common shares|ordinary shares|american depositary)\b",name)[0].strip(" ,.-")
        groups.setdefault(sym,"CIK:"+state["sec_map"][sym] if sym in state.get("sec_map",{}) else ("NAME:"+name if name else sym))
    ISSUER_GROUPS.clear();ISSUER_GROUPS.update(groups)
    now=datetime.now(timezone.utc)
    report,receipt=run_cycle(state,ring,now,sessions_for(now,state["anchor"]),disclosures=events,
                             breadth_loader=recent_prices,breadth_universe=current,fund_plan=fund_plan,ownership_external=ownership_external,ownership_extra=own_extra,peer_candidates=peer_candidates)
    report["discovery"]["peer_source"]=peer_status
    report.update({"ownership_source":{k:v for k,v in ownership_status.items() if k not in ("seen","records_cache")},"disclosure_status":status,"sec_issuers_queried":sec_ok,"sec_priority_queue":len(state.get("sec_queue",{})),"sec_errors":dict(errors),"sec_index_status":index_status,
                   "universe_status":universe_status,"current_directory_symbols":len(members),
                   "directory_exchanges":dict(Counter(x["exchange"] for x in members.values())),
                   "current_membership_only_not_point_in_time":True,"issuer_identity_policy":"FROZEN_CIK_OR_NAME_PROXY"})
    from universe_observations import health
    report["directory_observations"]={k:{**health(state.get(k+"_directory_observations",{})),
        "status":state.get(k+"_directory_observation_status","NOT_OBSERVED")} for k in ("sec","exchange")}
    persist(sp,state);persist(out/"latest.json",report);persist(out/"receipt.json",receipt)
    print(json.dumps({k:v for k,v in report.items() if k not in ("historical_results","forward_results","matched_control_results","archival_event_results","historical_catalog","shocks")},indent=2))

if __name__=="__main__":main()
