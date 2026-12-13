"""SEC EDGAR public read-only API. No SEC filing/submission credentials required."""
import json,os,re,time
from datetime import datetime,timezone,timedelta,date
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from fsi_engine import key,clock,finite,relative

ITEMS={"1.01":"contract","1.02":"contract","2.01":"contract","2.02":"financial","2.03":"financial",
       "2.04":"financial","2.05":"financial","2.06":"financial","3.01":"regulatory","3.02":"ownership",
       "3.03":"ownership","4.01":"financial","4.02":"financial","5.01":"ownership","5.02":"ownership",
       "5.03":"ownership","5.07":"ownership","7.01":"other","8.01":"other","1.05":"regulatory"}
FORMS={"10-K":"financial","10-Q":"financial","20-F":"financial","40-F":"financial","6-K":"other",
       "4":"ownership","SC 13D":"ownership","SC 13G":"ownership","SCHEDULE 13D":"ownership","SCHEDULE 13G":"ownership",
       "S-1":"ownership","S-3":"ownership","F-1":"ownership","424B5":"ownership","8-K":"other"}
TAGS={"revenue":("RevenueFromContractWithCustomerExcludingAssessedTax","Revenues","SalesRevenueNet"),
      "income":("NetIncomeLoss","ProfitLoss"),"cash":("CashAndCashEquivalentsAtCarryingValue",),
      "equity":("StockholdersEquity",),"debt":("LongTermDebtCurrent","LongTermDebtNoncurrent"),
      "operating_cash":("NetCashProvidedByUsedInOperatingActivities",),"shares":("CommonStockSharesOutstanding",)}

class SEC:
    def __init__(self,email=None,loader=None):
        self.email=(email if email is not None else os.getenv("SEC_CONTACT_EMAIL","")).strip()
        self.ready=bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",self.email))
        self.loader=loader;self.last=0.;self.blocked=False;self.errors={}
    def get(self,url,as_text=False):
        if not self.ready or self.blocked:raise ValueError("SEC_NOT_READY")
        time.sleep(max(0,.25-(time.monotonic()-self.last)));self.last=time.monotonic()
        req=Request(url,headers={"User-Agent":"US Scanner personal research "+self.email,"Accept":"text/plain, */*" if as_text else "application/json"})
        try:
            if self.loader:return self.loader(url)
            with urlopen(req,timeout=15) as r:raw=r.read(30_000_001)
        except HTTPError as e:
            if e.code in (403,429):self.blocked=True
            raise
        if len(raw)>30_000_000:raise ValueError("SEC response capacity")
        return raw.decode("utf-8",errors="replace") if as_text else json.loads(raw)
    def mapping(self):
        obj=self.get("https://www.sec.gov/files/company_tickers_exchange.json")
        fields=obj["fields"];out={}
        for row in obj["data"]:
            r=dict(zip(fields,row));tick=str(r["ticker"]).upper().replace(".","-")
            out[tick]=str(int(r["cik"])).zfill(10)
        if len(out)<1000:raise ValueError("SEC mapping incomplete")
        return out
    def index(self,day):
        quarter=(day.month-1)//3+1
        url=f"https://www.sec.gov/Archives/edgar/daily-index/{day.year}/QTR{quarter}/master.{day:%Y%m%d}.idx"
        return parse_index(self.get(url,as_text=True))
    def events(self,symbol,cik,now,with_facts=True):
        cik=str(int(cik)).zfill(10)
        obj=self.get("https://data.sec.gov/submissions/CIK"+cik+".json")
        recent=obj["filings"]["recent"]
        facts={}
        if with_facts:
            try:facts=self.get("https://data.sec.gov/api/xbrl/companyfacts/CIK"+cik+".json").get("facts",{}).get("us-gaap",{})
            except Exception as exc:
                k="facts_"+error_code(exc);self.errors[k]=self.errors.get(k,0)+1
        return parse_filings(symbol,cik,recent,facts,now)

def magnitude(facts,acc,filing):
    moves=[]
    for aliases in TAGS.values():
        before=len(moves)
        for tag in aliases:
            units=facts.get(tag,{}).get("units",{})
            for unit,rows in units.items():
                if unit not in ("USD","shares"):continue
                current=[r for r in rows if r.get("accn")==acc and finite(r.get("val")) and r.get("end")]
                for r in current:
                    end=date.fromisoformat(r["end"]); start=date.fromisoformat(r["start"]) if r.get("start") else None
                    candidates=[]
                    for q in rows:
                        if not finite(q.get("val")) or not q.get("filed") or q["filed"]>=filing or not q.get("end"):continue
                        try:
                            prev=date.fromisoformat(q["end"]); qstart=date.fromisoformat(q["start"]) if q.get("start") else None
                            if not 330<=(end-prev).days<=400 or (start is None)!=(qstart is None):continue
                            if start and abs((end-start).days-(prev-qstart).days)>15:continue
                        except ValueError:continue
                        candidates.append(q)
                    if candidates:
                        q=max(candidates,key=lambda v:v["filed"])
                        m=relative(r["val"],q["val"])
                        if finite(m):moves.append(abs(m))
            if len(moves)>before:break
    return max(moves) if moves else None

def parse_filings(symbol,cik,recent,facts,now):
    out=[]; seen=clock(now)
    fields=("form","accessionNumber","acceptanceDateTime","filingDate","items")
    for i,form in enumerate(recent.get("form",[])[:350]):
        if form.removesuffix("/A") not in FORMS:continue
        def val(k):
            a=recent.get(k,[]);return a[i] if i<len(a) else ""
        acc=val("accessionNumber");stamp=val("acceptanceDateTime");filing=val("filingDate")
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc):continue
        try:pub=clock(stamp.replace("Z","+00:00"))
        except (ValueError,TypeError,AttributeError):continue
        if not seen-timedelta(days=760)<=pub<=seen:continue
        root=form.removesuffix("/A")
        families={ITEMS[x] for x in re.findall(r"\d\.\d{2}",val("items") or "") if x in ITEMS} if root=="8-K" else set()
        families=families or {FORMS[root]}
        for fam in sorted(families):
            size=magnitude(facts,acc,filing) if fam=="financial" else None
            out.append({"id":key("SEC",cik,acc,fam),"symbol":symbol,"family":fam,"tier":"authorized_disclosure",
                        "published_at":pub.isoformat(),"first_seen":seen.isoformat(),"archival_observed_at":pub.isoformat(),
                        "materiality":size,"source":"SEC_EDGAR","accession":acc,"cik":cik,"form":form,"primary_document":val("primaryDocument")})
    return out

def parse_index(text):
    if "CIK|Company Name|Form Type|Date Filed|Filename" not in text:raise ValueError("SEC index schema")
    out=set()
    for line in text.splitlines():
        parts=line.split("|")
        if len(parts)!=5 or not parts[0].isdigit():continue
        if parts[2].removesuffix("/A") in FORMS:out.add(str(int(parts[0])).zfill(10))
    return out

def error_code(exc):
    return "HTTP_"+str(exc.code) if isinstance(exc,HTTPError) else type(exc).__name__

def collect(sec,state,members,targets,now,priority_pool=None):
    """Company submissions are the core source; the daily index only adds priority.
    A denial stops all SEC requests in that cycle. Optional index failures are
    isolated, with a persisted cooldown for that optional resource.
    """
    from collections import Counter
    from zoneinfo import ZoneInfo
    now=clock(now);day=now.astimezone(ZoneInfo("America/New_York")).date();today=day.isoformat()
    errors=Counter();events=[];ok=0;index_status="NOT_ATTEMPTED"
    if not sec.ready:return events,0,"SEC_CONTACT_NOT_CONFIGURED",errors,index_status
    until=state.get("sec_core_cooldown_until")
    if until and clock(until)>now:return events,0,"SEC_CORE_COOLDOWN",errors,index_status
    if state.get("sec_map_date")!=today:
        try:
            state["sec_map"]=sec.mapping();state["sec_map_date"]=today
            from universe_observations import record
            try:
                state["sec_directory_observation_status"]=record(
                    state.setdefault("sec_directory_observations",{}),today,
                    [str(s)+":"+str(cik) for s,cik in state["sec_map"].items()],retain=True)
            except ValueError:
                state["sec_directory_observation_status"]="OBSERVATION_REJECTED"
        except Exception as exc:errors["mapping_"+error_code(exc)]+=1
    mapping=state.get("sec_map",{})
    queue=state.setdefault("sec_queue",{});days=state.setdefault("sec_index_days",{})
    for ds in list(days):
        if (day-date.fromisoformat(ds)).days>45:del days[ds]
    for sym,ds in list(queue.items()):
        if (day-date.fromisoformat(ds)).days>30:del queue[sym]
    # Previously discovered priorities cannot starve the independent base rotation.
    ordered=[s for s in sorted(queue,key=lambda s:(queue[s],s)) if s not in targets]
    if priority_pool is None:
        priority=ordered[:12]
    else:
        # Keep shallow filing discovery outside the target pool, not company facts.
        focused=[s for s in ordered if s in priority_pool][:9]
        broad=[s for s in ordered if s not in priority_pool][:12-len(focused)]
        priority=focused+broad
        priority.extend(s for s in ordered if s not in priority and len(priority)<12)
    for sym in list(dict.fromkeys(list(targets)+priority)):
        if sec.blocked:break
        if sym not in mapping:continue
        try:
            events.extend(sec.events(sym,mapping[sym],datetime.now(timezone.utc).isoformat(),with_facts=sym not in priority))
            ok+=1;queue.pop(sym,None)
        except Exception as exc:errors["submissions_"+error_code(exc)]+=1
    errors.update(sec.errors)
    core_blocked=sec.blocked
    if core_blocked:
        state["sec_core_cooldown_until"]=(now+timedelta(hours=12)).isoformat()
        index_status="NOT_ATTEMPTED_CORE_DENIED"
    elif not mapping:
        index_status="NOT_ATTEMPTED_NO_MAPPING"
    else:
        until=state.get("sec_index_cooldown_until")
        if until and clock(until)>now:index_status="COOLDOWN"
        else:
            index_status="READY"
            reverse={}
            for sym,cik in mapping.items():
                if sym in members:reverse.setdefault(cik,[]).append(sym)
            for offset in range(1,6):
                dd=day-timedelta(days=offset);ds=dd.isoformat()
                if dd.weekday()>=5 or ds in days:continue
                try:
                    ciks=sec.index(dd);days[ds]=len(ciks)
                    for cik in ciks:
                        for sym in reverse.get(cik,[]):queue.setdefault(sym,ds)
                except Exception as exc:
                    errors["index_"+error_code(exc)]+=1;index_status="PARTIAL"
                    if sec.blocked:
                        # Do not attempt further requests after a 403/429. Index
                        # is optional and will not be retried on each cycle.
                        state["sec_index_cooldown_until"]=(now+timedelta(days=7)).isoformat()
                        index_status="DENIED_COOLDOWN";break
    core_errors=any(not k.startswith("index_") for k in errors)
    status=("SEC_PARTIAL" if ok and (core_errors or core_blocked) else
            "SEC_READY" if ok and index_status=="READY" else
            "SEC_CORE_READY_INDEX_DEFERRED" if ok else
            "SEC_SOURCE_UNAVAILABLE" if core_errors or core_blocked or not mapping else "SEC_NO_MATCHING_ISSUERS")
    return events,ok,status,errors,index_status
