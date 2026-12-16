"""Bounded US provider adapters; no raw provider documents persisted."""
from datetime import datetime, timezone, timedelta
import re
import unicodedata
from fsi_engine import finite, relative, materiality, key, clock


METRICS = {
    "revenue": ("Total Revenue",), "net_income": ("Net Income", "Net Income Common Stockholders"),
    "ebitda": ("EBITDA", "Normalized EBITDA"), "operating_income": ("Operating Income",),
    "debt": ("Total Debt",), "cash": ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"),
    "equity": ("Stockholders Equity",), "free_cash_flow": ("Free Cash Flow",)}
WORDS = {
    "contract": ("sozlesme","ihale","siparis","anlasma","contract","order","award","agreement","acquisition","birlesme","satin alma"),
    "financial": ("bilanco","kar","zarar","hasilat","earnings","revenue","profit","financial","finansal"),
    "ownership": ("geri alim","sermaye","ortak","buyback","shareholder","offering","dilution","split"),
    "regulatory": ("tesvik","lisans","izin","patent","approval","license","regulation","regulatory","fda"),
    "macro": ("faiz","enflasyon","doviz","interest rate","inflation","commodity"),
    "valuation": ("degerleme","valuation","target price","hedef fiyat"),
    "liquidity": ("likidite","liquidity","short squeeze"),
    "technical": ("teknik","technical","breakout"),
    "attention": ("spekulasyon","rumor","soylenti","viral")}

def normalize(v):
    return " ".join(re.sub(r"[^a-z0-9 ]"," ",unicodedata.normalize("NFKD",str(v).casefold().replace("ı","i")).encode("ascii","ignore").decode()).split())

def classify(text):
    normalized=" "+normalize(text)+" "
    return next((fam for fam,terms in WORDS.items() if any(" "+term+" " in normalized for term in terms)), "other")

def numeric(v):
    try:
        x=float(v)
        return x if finite(x) else None
    except (ValueError,TypeError,OverflowError):return None

def _daily_rows(sub, session=None, evidence=None):
    if sub.index.has_duplicates or sub.columns.has_duplicates:
        if evidence is not None and session is not None:
            exact=sub[[ts.date().isoformat()==session for ts in sub.index]]
            evidence["target_present"]=bool(exact.notna().to_numpy().any())
        return {}
    rows={}
    for ts,r in sub.iterrows():
        day=ts.date().isoformat()
        values=tuple(numeric(r.get(c)) for c in ("Open","High","Low","Close","Volume"))
        if all(v is not None for v in values):rows[day]=values
        if evidence is not None and day==session and r.notna().any():
            evidence["target_present"]=True
    return rows

def _download_rows(frame, symbols, session=None, evidence=None):
    # A flat OHLCV frame has no identity column: only a single requested
    # instrument can be attributed to it. Never assign flat data to a batch.
    import pandas as pd
    result={}
    if frame is None or frame.empty:return result
    if not isinstance(frame.columns,pd.MultiIndex):
        if len(symbols)==1:
            rows=_daily_rows(frame, session, evidence.setdefault(symbols[0],{}) if evidence is not None else None)
            if rows:result[symbols[0]]=rows
        return result
    for s in symbols:
        if s not in frame.columns.get_level_values(0):continue
        rows=_daily_rows(frame[s], session, evidence.setdefault(s,{}) if evidence is not None else None)
        if rows:result[s]=rows
    return result

def daily(symbols, days=850, *, diagnostic_session=None, evidence=None):
    import yfinance as yf
    from datetime import date
    bounds={"start":(datetime.now(timezone.utc)-timedelta(days=days)).date().isoformat()}
    if diagnostic_session is not None:
        target=date.fromisoformat(diagnostic_session)
        bounds={"start":(target-timedelta(days=days)).isoformat(),
                "end":(target+timedelta(days=1)).isoformat()}
    frame=yf.download(symbols,**bounds,interval="1d",auto_adjust=True,actions=False,
                      progress=False,threads=4 if len(symbols)>1 else False,timeout=12,group_by="ticker")
    result=_download_rows(frame,symbols,diagnostic_session,evidence)
    if diagnostic_session is not None:
        return {s:{d:r for d,r in rows.items() if d<=diagnostic_session} for s,rows in result.items()}
    return result

def benchmark_history(session, *, evidence=None):
    """Same IWM identity and adjusted OHLCV convention; no proxy or forward fill."""
    import yfinance as yf
    from datetime import date
    from fsi_engine import INDEX
    target=date.fromisoformat(session)
    frame=yf.Ticker(INDEX).history(start=(target-timedelta(days=850)).isoformat(),
        end=(target+timedelta(days=1)).isoformat(),interval="1d",auto_adjust=True,
        actions=False,timeout=12,raise_errors=True)
    return {d:r for d,r in _daily_rows(frame,session,evidence).items() if d<=session}

def chart_benchmark_rows(payload,start,session,*,evidence=None):
    """Exact IWM identity, New York session and adjusted daily OHLCV."""
    from fsi_engine import INDEX, valid
    from zoneinfo import ZoneInfo
    chart=payload["chart"]
    if chart.get("error") or len(chart.get("result") or [])!=1:return {}
    data=chart["result"][0];meta=data["meta"]
    if tuple(meta.get(k) for k in ("symbol","exchangeTimezoneName","dataGranularity","currency","instrumentType"))!=(
        INDEX,"America/New_York","1d","USD","ETF"):return {}
    stamps=data["timestamp"];q=data["indicators"]["quote"];a=data["indicators"]["adjclose"]
    if len(q)!=1 or len(a)!=1:return {}
    arrays=[q[0][k] for k in ("open","high","low","close","volume")]+[a[0]["adjclose"]]
    if not stamps or len(stamps)>900 or any(len(x)!=len(stamps) for x in arrays):return {}
    tz=ZoneInfo("America/New_York");rows={};seen=set()
    for stamp, raw in zip(stamps,zip(*arrays)):
        if type(stamp) is not int:return {}
        day=datetime.fromtimestamp(stamp,tz).date().isoformat()
        if not start<=day<=session:continue
        if day in seen:return {}
        seen.add(day)
        if evidence is not None and day==session and any(x is not None for x in raw):
            evidence["target_present"]=True
        o,h,l,c,v,adj=map(numeric,raw)
        if None in (o,h,l,c,v,adj) or c<=0 or adj<=0:continue
        ratio=adj/c
        row=(o*ratio,h*ratio,l*ratio,adj,v)
        if valid(row):rows[day]=row
    return rows

def benchmark_chart(session,*,evidence=None):
    from datetime import date,time
    from fsi_engine import INDEX
    import json
    from urllib.parse import urlencode
    from urllib.request import Request,urlopen
    from zoneinfo import ZoneInfo
    target=date.fromisoformat(session);start=target-timedelta(days=850);end=target+timedelta(days=1)
    tz=ZoneInfo("America/New_York")
    query=urlencode({"period1":int(datetime.combine(start,time.min,tz).timestamp()),
        "period2":int(datetime.combine(end,time.min,tz).timestamp()),"interval":"1d","includeAdjustedClose":"true"})
    request=Request(f"https://query1.finance.yahoo.com/v8/finance/chart/{INDEX}?{query}",
                    headers={"User-Agent":"Mozilla/5.0","Accept":"application/json"})
    with urlopen(request,timeout=10) as response:
        payload=response.read(524289)
    if len(payload)>524288:return {}
    return chart_benchmark_rows(json.loads(payload),start.isoformat(),session,evidence=evidence)


def frame_values(frame, names, col):
    for name in names:
        if name in frame.index:
            v=numeric(frame.loc[name,col])
            if v is not None:return v
    return None

def snapshot(ticker):
    """Only latest actually retrieved statements; fiscal date is NOT publication time."""
    import yfinance as yf
    t=yf.Ticker(ticker)
    frames=[]
    for name in ("quarterly_income_stmt","quarterly_balance_sheet","quarterly_cashflow"):
        try:frames.append(getattr(t,name))
        except Exception:continue
    metrics={}
    for frame in frames:
        if frame is None or frame.empty:continue
        cols=sorted(frame.columns,reverse=True)
        for name,aliases in METRICS.items():
            v=frame_values(frame,aliases,cols[0])
            if v is None:continue
            period=cols[0].date().isoformat()
            previous=frame_values(frame,aliases,cols[1]) if len(cols)>1 else None
            yearcol=next((x for x in cols[1:] if 330<=(cols[0]-x).days<=400),None)
            yoy=frame_values(frame,aliases,yearcol) if yearcol is not None else None
            metrics[name]={"period":period,"value":v,"qoq":relative(v,previous),"yoy":relative(v,yoy)}
    # Failures of one adapter must not discard statement observations.
    try: info=t.get_info() or {}
    except Exception:info={}
    float_data={k:numeric(info.get(k)) for k in ("floatShares","sharesOutstanding","heldPercentInsiders","heldPercentInstitutions","marketCap","trailingPE","priceToBook","enterpriseToEbitda")}
    name=info.get("longName") or info.get("shortName") or ""
    return {"metrics":metrics,"structure":float_data,"name":str(name)[:160]}, t

def snapshot_events(sym,old,new,now):
    events=[]
    # Baseline isn't an event; only a new reported period or material revision is new evidence.
    if not old:return events
    for k,current in new["metrics"].items():
        prior=old.get("metrics",{}).get(k)
        if not prior or current["period"]<prior["period"]:continue
        if current["period"]==prior["period"] and current["value"]==prior["value"]:continue
        move=current.get("yoy")
        if not finite(move):move=relative(current["value"],prior["value"])
        size=abs(move) if finite(move) else None
        events.append({"id":key("statement",k,current["period"],current["value"]),"symbol":sym,"family":"financial","tier":"reported_snapshot",
                       "published_at":now,"first_seen":now,"materiality":size,"detail":k,
                       "revision":current["period"]==prior["period"],"publication_known":False,"directional_change":move})
    for k in ("floatShares","sharesOutstanding"):
        a,b=new["structure"].get(k),old.get("structure",{}).get(k)
        move=relative(a,b)
        if move is not None and abs(move)>=.02:
            events.append({"id":key("ownership",k,a,b,now[:10]),"symbol":sym,"family":"ownership","tier":"reported_snapshot",
                           "published_at":now,"first_seen":now,"materiality":abs(move),"directional_change":move,"detail":k})
    return events

def news_events(sym, ticker, name, now):
    # Yahoo news is an unverified lead; require exact company identity words in title
    # or tagged ticker. No raw article text or URL is stored.
    rows=ticker.get_news(count=10) or []
    found=[]; n=normalize(name)
    for row in rows:
        c=row.get("content",row); title=c.get("title",""); pub=c.get("pubDate") or c.get("displayTime")
        if not pub:continue
        try: t=clock(pub.replace("Z","+00:00"))
        except (ValueError,TypeError,AttributeError):continue
        if not clock(now)-timedelta(days=7)<=t<=clock(now):continue
        tickers=list(row.get("relatedTickers",[]) or [])
        finance=((c.get("finance") or {}).get("stockTickers") or [])
        tickers+= [x.get("symbol") for x in finance if isinstance(x,dict)]
        if sym not in tickers and (len(n)<8 or " "+n+" " not in " "+normalize(title)+" "):continue
        ident=c.get("id") or row.get("id") or key(title,pub)
        found.append({"id":key("news",ident),"symbol":sym,"family":classify(title),"tier":"news_lead",
                      "published_at":t.isoformat(),"first_seen":now,"materiality":None})
    # Duplicate category stories are grouped by the caller before scoring.
    return found

def gdelt_news(sym,name,now):
    """Public news index fallback, not an official issuer disclosure."""
    import json
    from urllib.parse import urlencode
    from urllib.request import Request,urlopen
    n=normalize(name)
    if len(n)<12 or len(n.split())<2:return []
    query='"'+str(name).replace('"','')[:120]+'"'
    url="https://api.gdeltproject.org/api/v2/doc/doc?"+urlencode({
        "query":query,"mode":"artlist","format":"json","maxrecords":20,"timespan":"7d"})
    with urlopen(Request(url,headers={"User-Agent":"BIST-FSI research/1.0"}),timeout=10) as response:
        payload=json.loads(response.read(512*1024))
    found=[]
    for a in payload.get("articles",[]):
        title=a.get("title","")
        if " "+n+" " not in " "+normalize(title)+" ":continue
        try: seen=datetime.strptime(a["seendate"],"%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except (KeyError,ValueError,TypeError):continue
        if not clock(now)-timedelta(days=7)<=seen<=clock(now):continue
        found.append({"id":key("gdelt",a.get("url",title)),"symbol":sym,"family":classify(title),"tier":"news_lead",
                      "published_at":seen.isoformat(),"first_seen":now,"materiality":None,"publication_known":False})
    return found
