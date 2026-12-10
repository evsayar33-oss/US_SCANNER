"""Bounded daily US research with a separate durable state and explicit gaps."""
from datetime import datetime, timezone, timedelta, date
from pathlib import Path
from collections import Counter
from statistics import median
from zoneinfo import ZoneInfo
import argparse, json, math, os, time

from universe import refresh
from sec_source import SEC
from fsi_engine import *
from fsi_validation import POLICY, pbo_dsr, ml_evaluation, build_panel
from fsi_discovery import evaluate as discover, attach_event as discovery_event, forward_price as discovery_price, overview as discovery_overview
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
    if len(raw.encode())>MAX_STATE:raise ValueError("FSI_STATE_CAPACITY: checkpoint preserved; no evidence silently deleted")
    tmp=path.with_suffix(".tmp");tmp.write_text(raw+"\n");tmp.replace(path)

def run_cycle(state,names,now,sessions,price_loader=daily,snapshot_loader=snapshot,news_loader=news_events,disclosures=(),fallback_loader=gdelt_news,clock_now=lambda:datetime.now(timezone.utc)):
    today=now.astimezone(TR).date().isoformat()
    anchor=state["anchor"]; cutoff=(date.fromisoformat(anchor)-timedelta(days=1)).isoformat()
    start=(date.fromisoformat(anchor)-timedelta(days=730)).isoformat()
    split=(date.fromisoformat(anchor)-timedelta(days=180)).isoformat()
    selected=rotate(names,state["cursor"],BATCH)
    fund=rotate(names,state["fund_cursor"],FUND_BATCH)
    event_symbols=[e["symbol"] for e in disclosures if e["symbol"] in names]
    # Fair base rotation plus a bounded queue for due observations and their controls.
    pending=list(state["pending"].values())
    pending.sort(key=lambda p:p["signal_day"])
    due=[]
    for p in pending:
        for s in [p["symbol"],*p.get("controls",[])]:
            if s not in due and s not in selected and s not in fund:due.append(s)
    extra=list(dict.fromkeys(event_symbols+due))[:24]
    asked=list(dict.fromkeys(selected+fund+extra))
    errors=Counter()
    try: series=price_loader(asked+[INDEX,"SPY","QQQ","^VIX","DX-Y.NYB","GC=F","CL=F"])
    except Exception as exc:
        series={};errors["price_"+type(exc).__name__]+=1
    market=series.get(INDEX,{})
    d=sessions[-1] if sessions else None
    benchmark_recovery="NOT_NEEDED"
    # A failed batch index request must not freeze the research frontier.
    # Retry the identical benchmark in isolation; never mix benchmark identities.
    if d and not valid(market.get(d)):
        benchmark_recovery="UNAVAILABLE"
        for attempt in range(2):
            try:
                candidate=price_loader([INDEX]).get(INDEX,{})
                if valid(candidate.get(d)):
                    series[INDEX]=market=candidate
                    benchmark_recovery="RECOVERED"
                    break
            except Exception as exc:
                errors["benchmark_retry_"+type(exc).__name__]+=1
        if benchmark_recovery=="UNAVAILABLE":errors["benchmark_missing_after_retry"]+=1
    market_ready=bool(d and valid(market.get(d)))
    macro={}
    if len(sessions)>1:
        prev=sessions[-2]
        for sym in ("SPY","QQQ","^VIX","DX-Y.NYB","GC=F","CL=F"):
            a,b=series.get(sym,{}).get(prev),series.get(sym,{}).get(d)
            if valid(a) and valid(b):macro[sym]=round(10000*(b[3]/a[3]-1),2)
    available={s for s in asked if d and valid(series.get(s,{}).get(d))}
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
        if s in available:item["last_price"]=d
    # Historical archive bounds are fixed at inception. Each issuer enters once;
    # same cohort cutoff is computed with prior volumes only.
    todo=[s for s in selected if s not in state["historical"] and s in series]
    complete=0
    discovery_receipts=[]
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
            counts=historical_scan(s,rows,market,sessions,start,cutoff,split,state["historical_stats"],cutoffs)
            if not counts["valid_days"]:
                state["historical"][s]={**counts,"status":"NO_LOW_LIQ_SAMPLE","coverage":round(usable/len(expected),3)}
            else:
                state["historical"][s]={**counts,"status":"MEASURED","coverage":round(usable/len(expected),3)}
            complete+=1
        panel=state.setdefault("pbo_panel",{})
        panel_done=state.setdefault("pbo_panel_done",{})
        for sym in selected:
            if sym in panel_done or sym not in state["historical"] or sym not in series:continue
            if sum(valid(series[sym].get(x)) for x in sessions if start<=x<=cutoff)<.8*sum(start<=x<=cutoff for x in sessions):continue
            build_panel(sym,series[sym],market,sessions,start,cutoff,split,cutoffs,panel)
            panel_done[sym]=True
    if market_ready:
        if cutoffs:discovery_receipts=discover(state,series,market,sessions,selected,cutoffs,start,cutoff,split)
        state["cursor"]+=len(selected)
    # Capture financial reports and ownership changes prospectively, no historical publication inference.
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
        marks=[]
        for h in HORIZONS:
            result=window(series[sym],market,sessions,ix,h)
            for direction in (1,-1):
                add(state.setdefault("archival_event_stats",{}),f"{e['family']}:H{h}:D{direction}",cohort(sym),sym,sessions[ix],result,direction)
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
    state["fund_cursor"]+=len(fund)
    state["source_status"]={"date":today,"errors":dict(errors),"counts":dict(source)}
    observed=clock_now()
    obs_day=observed.astimezone(TR).date().isoformat()
    # Never call a post-shock headline an antecedent; compare published time to
    # the START of the previous session conservatively, not the close.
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
                                      "registered":p["registered"],"discovery_rule_ids":[r["id"] for r in p.get("price_rules",[])],"attribution":"NOT_ESTABLISHED"})
            event_by_symbol.setdefault(s,[]).append(e)
            context_id=key("context",s,e["id"])
            archive.setdefault(context_id,{"symbol":s,"family":e["family"],"tier":e["tier"],
                "published_at":e["published_at"],"first_seen":e["first_seen"]})
        except (ValueError,TypeError,KeyError):errors["invalid_event"]+=1
    # A development-positive rule enters prospective observation even if an
    # independent group is still too small. No retroactive entry or refitting.
    active_price=[]
    for r in rules():
        rid=key(VERSION,r); parts=state["historical_stats"].get(rid,{})
        dev=parts.get("development")
        if not dev or summary(dev,"development")["status"]!="BROAD_SAMPLE_POSITIVE_SCREEN_ONLY":continue
        if any(summary(parts[k],k)["status"]=="NO_PASS" for k in ("time_holdout","issuer_holdout") if k in parts):continue
        active_price.append((rid,r))
    for sym in sorted(low):
        f=f_latest[sym]
        active=[(rid,r) for rid,r in active_price if matches(r,f)]
        active.extend(discovery_price(state,series,market,sessions,sym))
        if not active:continue
        eid=key("price-prospective",sym,d)
        if eid in state["event_seen"] or len(state["pending"])>=2500:continue
        # At most one registration per actual priced session and issuer.
        state["event_seen"][eid]=iso(observed)
        peers=[q for q in selected if q!=sym and q in f_latest]
        controls=sorted(peers,key=lambda q:abs(math.log(f_latest[q]["turnover"]/f["turnover"])))[:3]
        state["pending"][eid]={"symbol":sym,"signal_day":obs_day,"registered":iso(observed),"published_at":iso(observed),"first_seen":iso(observed),
            "tier":"market_proxy","family":"technical","rules":[],"price_rules":[{"id":rid,"horizon":r["horizon"],"direction":r["direction"]} for rid,r in active],
            "horizons":sorted({r["horizon"] for _,r in active}),"controls":controls,"pre_event_shock":shock(f),"low_liquidity":True,"materiality":None,"attribution":"NOT_ESTABLISHED"}
        registrations.append({"id":eid,"symbol":sym,"family":"technical","tier":"market_proxy","registered":iso(observed),"price_rules":[rid for rid,_ in active],"attribution":"NOT_ESTABLISHED"})
    shocks=[]
    # Retrospective detection catches shocks between rotations, not just the latest day.
    for i in range(max(61,len(sessions)-20),len(sessions)):
        day=sessions[i]
        feats={s:f for s in selected if s in series and (f:=features(series[s],market,sessions,i))}
        c=cut([v["turnover"] for v in feats.values()])
        if c is None:continue
        for s,f in feats.items():
            if f["turnover"]>c or not shock(f):continue
            if state["last_shock_day"].get(s,"")>=day:continue
            state["last_shock_day"][s]=day
            midnight=datetime.combine(date.fromisoformat(day),datetime.min.time(),tzinfo=TR)
            candidates=[e for e in archive.values() if e["symbol"]==s and midnight-timedelta(days=14)<=clock(e["published_at"])<midnight]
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
    report_stats={}
    for rid,parts in state["historical_stats"].items():
        report_stats[rid]={k:summary(v,k) for k,v in parts.items()}
    # Discovery and both independent screens necessary; not an ACCEPT.
    passing=[rid for rid,v in report_stats.items() if all(v.get(k,{}).get("status")=="BROAD_SAMPLE_POSITIVE_SCREEN_ONLY" for k in ("development","time_holdout","issuer_holdout"))]
    forward={k:{**state.get("forward_archive",{}).get(k,{}),**{b:summary(v,b) for b,v in parts.items()}} for k,parts in state["forward_stats"].items()}
    controls={k:{**state.get("control_archive",{}).get(k,{}),**{b:summary(v,b,control=True) for b,v in parts.items()}} for k,parts in state["control_stats"].items()}
    forward_candidates=[]
    # Keep archived V1 summaries readable, but do not count their legacy gate as V2 evidence.
    awaiting=[];mixed=[]
    for rid,v in report_stats.items():
        if v.get("development",{}).get("status")=="BROAD_SAMPLE_POSITIVE_SCREEN_ONLY":
            checks=[v.get(k,{}).get("status","INSUFFICIENT") for k in ("issuer_holdout","time_holdout")]
            if "NO_PASS" in checks:mixed.append(rid)
            elif "INSUFFICIENT" in checks:awaiting.append(rid)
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
    catalog=[{"id":key(VERSION,r),**r} for r in rules()]
    samples=state.setdefault("ml_samples",{})
    if len(samples)>3000:
        # Raw outcome receipts remain immutable.
        for k in sorted(samples,key=lambda k:samples[k]["exit"])[:-3000]:del samples[k]
    report={"discovery":discovery_overview(state),"evaluation_policy":POLICY,"pbo_dsr":pbo_dsr(state.get("pbo_panel",{}),catalog,net_aligned=True),"ml":ml_evaluation(samples),"screen_waiting_for_evidence":awaiting,"screen_mixed_or_failed_holdout":mixed,"price_forward_rules_active":len(active_price),"schema":VERSION,"asof":iso(observed),"universe_candidates":len(names),"asked":len(asked),"price_fresh":len(available),
            "last_completed_session":d,"benchmark_ready":market_ready,"benchmark_recovery":benchmark_recovery,"macro_market_proxy_bps":macro,"low_liquidity_proxy_count":len(low),"cross_section_reference_count":sum(s in f_latest for s in selected),
            "historical_issuers":len(state["historical"]),"historical_waiting":len(names)-len(state["historical"]),"new_historical_issuers":complete,"historical_shocks":sum(x["shocks"] for x in state["historical"].values()),
            "historical_nonshocks":sum(x["nonshocks"] for x in state["historical"].values()),"historical_catalog":[{"id":key(VERSION,r),**r} for r in rules()],
            "all_market_screen_candidates":passing,"forward_repeated_candidates_research_only":forward_candidates,"historical_results":report_stats,"forward_results":forward,"matched_control_results":controls,"archival_event_results":{k:{b:summary(v) for b,v in parts.items()} for k,parts in state.get("archival_event_stats",{}).items()},
            "pending":len(state["pending"]),"source_counts":dict(source),"source_errors":dict(errors),"fundamental_ever":sum("last_fundamental" in x for x in coverage.values()),
            "price_ever":sum("last_price" in x for x in coverage.values()),"status":"PARTIAL_OR_STALE" if not market_ready or len(available)<.75*len(asked) else "PRICE_COHORT_READY",
            "sec_observed_events":len(disclosures),"shocks":shocks,
            "research_only":True,"trade_authorized":False,"causality_proven":False}
    return report,{"schema":VERSION,"asof":iso(observed),"registrations":registrations,"settled":settled,"shocks":shocks,"archival_events":hist_events,"discovery":discovery_receipts}

def main():
    p=argparse.ArgumentParser();p.add_argument("--dir",default="out/fsi");a=p.parse_args()
    now=datetime.now(timezone.utc);today=now.astimezone(TR).date().isoformat()
    out=Path(a.dir);out.mkdir(parents=True,exist_ok=True);sp=out/"state.json"
    state=json.loads(sp.read_text()) if sp.exists() else fresh_state(today)
    if state["version"]!=VERSION:raise ValueError("FSI schema mismatch")
    members,universe_status=refresh(state,now)
    # Stable ordered ring: membership changes append new listings and leave former symbols with
    # explicit missing observations; no claim of historical survivorship-free universe.
    ring=state.setdefault("universe_ring",[])
    if not ring:
        ring.extend(sorted(members,key=lambda s:key("rotation",s)))
    else:
        ring.extend(sorted(set(members)-set(ring),key=lambda s:key("rotation",s)))
    sec=SEC();events=[];errors=Counter();sec_ok=0
    status="SEC_CONTACT_NOT_CONFIGURED"
    if sec.ready:
        status="SEC_SOURCE_UNAVAILABLE"
        try:
            if state.get("sec_map_date")!=today:
                state["sec_map"]=sec.mapping();state["sec_map_date"]=today
            mapping=state.get("sec_map",{})
            targets=rotate(ring,state["fund_cursor"],FUND_BATCH)
            # Daily filing index is a discovery queue, not an event timestamp. Preserve
            # fair base rotation and add priority issuers with actual filings.
            queue=state.setdefault("sec_queue",{})
            days=state.setdefault("sec_index_days",{})
            reverse={}
            for sym,cik in mapping.items():
                if sym in members:reverse.setdefault(cik,[]).append(sym)
            for offset in range(1,6):
                dd=now.astimezone(TR).date()-timedelta(days=offset)
                ds=dd.isoformat()
                if dd.weekday()>=5 or ds in days or sec.blocked:continue
                try:
                    ciks=sec.index(dd);days[ds]=len(ciks)
                    for cik in ciks:
                        for sym in reverse.get(cik,[]):queue.setdefault(sym,ds)
                except Exception as exc:errors["index_"+type(exc).__name__]+=1
            for ds in list(days):
                if (now.astimezone(TR).date()-date.fromisoformat(ds)).days>45:del days[ds]
            for sym,ds in list(queue.items()):
                if (now.astimezone(TR).date()-date.fromisoformat(ds)).days>30:del queue[sym]
            priority=[s for s in sorted(queue,key=lambda s:(queue[s],s)) if s not in targets][:12]
            targets+=priority
            # Reuse stable issuer split when CIK is known; no retroactive split changes.
            for sym in targets:
                if sym not in mapping:continue
                if sec.blocked:break
                try:
                    events.extend(sec.events(sym,mapping[sym],iso(datetime.now(timezone.utc)),with_facts=sym not in priority))
                    sec_ok+=1;queue.pop(sym,None)
                except Exception as exc:errors[type(exc).__name__]+=1
            status="SEC_PARTIAL" if errors or sec.blocked else ("SEC_READY" if sec_ok else "SEC_NO_MATCHING_ISSUERS")
        except Exception as exc:errors[type(exc).__name__]+=1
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
    report,receipt=run_cycle(state,ring,now,sessions_for(now,state["anchor"]),disclosures=events)
    report.update({"disclosure_status":status,"sec_issuers_queried":sec_ok,"sec_priority_queue":len(state.get("sec_queue",{})),"sec_errors":dict(errors),
                   "universe_status":universe_status,"current_directory_symbols":len(members),
                   "directory_exchanges":dict(Counter(x["exchange"] for x in members.values())),
                   "current_membership_only_not_point_in_time":True,"issuer_identity_policy":"FROZEN_CIK_OR_NAME_PROXY"})
    persist(sp,state);persist(out/"latest.json",report);persist(out/"receipt.json",receipt)
    print(json.dumps({k:v for k,v in report.items() if k not in ("historical_results","forward_results","matched_control_results","archival_event_results","historical_catalog","shocks")},indent=2))

if __name__=="__main__":main()
