"""US 15-minute liquidity/price shock watch; no fills or order routing."""
from datetime import datetime,timezone,timedelta
from pathlib import Path
import argparse,json,math
from statistics import median
from zoneinfo import ZoneInfo
from fsi_engine import valid,key
from universe import refresh

ET=ZoneInfo("America/New_York")
BAR=timedelta(minutes=15)

def extract(rows,market,now,session):
    # All series use completed bars, calendar bounds, and preceding observations.
    if not rows or not market:return None
    t=max(rows)
    if not session[0]+BAR<=t<t+BAR<=session[1] or not timedelta(0)<=now-(t+BAR)<=2*BAR:return None
    if t not in market or t-BAR not in rows or t-BAR not in market:return None
    cur,prev,m,n=rows[t],rows[t-BAR],market[t],market[t-BAR]
    if not all(valid(r) for r in (cur,prev,m,n)) or cur[4]<=0:return None
    slot=t.astimezone(ET).time()
    history=[v[3]*v[4] for d,v in rows.items() if d<t and d.astimezone(ET).date()<t.astimezone(ET).date() and d.astimezone(ET).time()==slot and valid(v) and v[4]>0]
    if len(history)<8:return None
    turnover=median(history)
    excess=cur[3]/prev[3]-m[3]/n[3]
    return {"relative_turnover":cur[3]*cur[4]/turnover,"median_turnover_usd":turnover,"index_excess_bps":10000*excess,
            "signal_bar":t.isoformat()}

def run(state,now,loader=None):
    import exchange_calendars as xc
    cal=xc.get_calendar("XNYS"); day=now.astimezone(ET).date()
    if not cal.is_session(day):return {"status":"OUTSIDE_SESSION"}
    start,end=cal.session_open(day).to_pydatetime(),cal.session_close(day).to_pydatetime()
    if not start+BAR<=now<=end+BAR:return {"status":"OUTSIDE_SESSION"}
    members,source=refresh(state,now)
    names=sorted(members,key=lambda s:key("intraday",s));cursor=state.get("cursor",0)
    selected=[names[(cursor+i)%len(names)] for i in range(min(32,len(names)))]
    if loader is None:
        def loader(names):
            import yfinance as yf
            f=yf.download(names,period="30d",interval="15m",auto_adjust=False,threads=4,timeout=12,group_by="ticker",progress=False)
            out={}
            for sym in names:
                if sym not in f.columns.get_level_values(0):continue
                rows={}
                for t,r in f[sym].iterrows():
                    if t.tzinfo is None:continue
                    t=t.to_pydatetime().astimezone(timezone.utc)
                    if t+BAR>now:continue
                    row=tuple(float(r[k]) for k in ("Open","High","Low","Close","Volume"))
                    if valid(row):rows[t]=row
                out[sym]=rows
            return out
    try:series=loader(selected+["IWM"])
    except Exception:series={}
    benchmark=series.get("IWM",{})
    latest=max(benchmark) if benchmark else None
    benchmark_ready=bool(latest and start<=latest<end and timedelta(0)<=now-(latest+BAR)<=2*BAR)
    features={s:v for s in selected if (v:=extract(series.get(s,{}),benchmark,now,(start,end)))}
    coverage=state.setdefault("coverage",{})
    for sym in selected:
        meta=coverage.setdefault(sym,{"checks":0,"usable":0})
        meta["checks"]+=1;meta["usable"]+=int(sym in features)
    # A sparse cohort must never stall the fair rotation. No alert is generated
    # unless the original coverage gate passes; if benchmark fails retry same cohort.
    if benchmark_ready:state["cursor"]=cursor+len(selected)
    ready=benchmark_ready and len(features)>=max(8,.75*len(selected))
    cut=sorted(v["median_turnover_usd"] for v in features.values())
    threshold=cut[max(0,math.ceil(len(cut)*.35)-1)] if cut else 0
    alerts=[]
    if ready:
        for s,v in features.items():
            if v["median_turnover_usd"]<=threshold and v["relative_turnover"]>=2 and abs(v["index_excess_bps"])>=100:
                alerts.append({"symbol":s,**v,"attribution":"NOT_ESTABLISHED"})
    return {"status":"READY" if ready else "PARTIAL_OR_STALE","asof":now.isoformat(),"asked":len(selected),"fresh":len(features),
            "universe":len(names),"directory_status":source,"benchmark_ready":benchmark_ready,"missing_or_ineligible":len(selected)-len(features),"ever_usable":sum(v["usable"]>0 for v in coverage.values()),"cursor":state.get("cursor",0),"alerts":alerts,"benchmark":"IWM","trade_authorized":False}

def main():
    p=argparse.ArgumentParser();p.add_argument("--dir",default="out/intraday");a=p.parse_args()
    d=Path(a.dir);d.mkdir(parents=True,exist_ok=True);s=d/"state.json"
    state=json.loads(s.read_text()) if s.exists() else {}
    report=run(state,datetime.now(timezone.utc))
    from fsi import persist
    persist(s,state);persist(d/"latest.json",report)
    print(json.dumps(report,indent=2))
if __name__=="__main__":main()
