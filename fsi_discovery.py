"""Versioned, bounded deterministic hypothesis search; no orders, no future features.

Every recipe is canonical, every attempted sample is explicit, and a new recipe
does not overwrite a former result. Price history and fundamental live evidence
are deliberately different data lanes.
"""
from itertools import combinations
from collections import Counter
from statistics import mean
from math import comb,gcd
from datetime import date,timedelta
from time import monotonic
import numpy as np
import pandas as pd
from fsi_engine import key,valid,window,add,summary,cohort,HORIZONS

VERSION="FSI_DISCOVERY_1"
PRICE_FEATURES=("ema_stack","ema_distance","rsi","stoch_rsi","bollinger","cci","wavetrend","ichimoku",
                "supertrend","macd","atr","obv","mfi","cmf","vwap_distance","momentum","relative_momentum",
                "volatility","turnover","amihud","gap","range","drawdown","body","ichimoku_cloud","ema_order","fib_distance","fvg","range_break","momentum5","momentum60","relative_momentum5")
METHODS=("zscore","robust_z","percentile","relative_change","median_distance","slope","mean_distance","vol_adjusted_change")
MODES=("all","any","majority","mean_score")
EVENT_FEATURES=("materiality","fund_yoy","fund_qoq","float_ratio","debt_equity","cash_marketcap",
                "earnings_yield","book_marketcap","operating_margin","fcf_marketcap","event_age",
                "relative_turnover","price_z","price_excess","other_event_count","revenue_yoy","income_yoy","ebitda_yoy","debt_yoy","cash_yoy","fcf_yoy","equity_yoy","cash_ratio","turnover_marketcap")
EVENT_FAMILIES=("financial","contract","ownership","regulatory","valuation","macro","liquidity","technical","attention","other")
TIERS=("authorized_disclosure","reported_snapshot","news_lead","market_proxy")
# Grammar order, not a claim that each formula is economically sensible for every
# signal. Invalid/constant inputs are never turned into zero. Size/limits explicit.
BUDGET=4
ROUNDS=3
MAX_ACTIVE=32
MAX_EVENT=128
MAX_WINNERS=96
MAX_WAITING=32
MAX_MUTATIONS=512
MAX_SEEN=100000
STEPS=(10,20,40,60)
LEVELS=(1.,1.5,2.)
DIRECTIONS=(1,-1)

def recipe_id(r):
    # provenance excluded from identity; sorting predicates makes AND commutative
    core={k:v for k,v in r.items() if k not in ("id","parent","origin")}
    core["conditions"]=sorted(core["conditions"],key=lambda c:tuple(str(c[k]) for k in sorted(c)))
    return key(VERSION,core)

def unrank_combination(n,k,rank):
    out=[];lo=0
    for remaining in range(k,0,-1):
        for v in range(lo,n):
            count=comb(n-v-1,remaining-1) if n-v-1>=remaining-1 else 0
            if rank<count:out.append(v);lo=v+1;break
            rank-=count
        else:raise ValueError("combination rank")
    return out

def mixed(n,radices):
    out=[]
    for r in radices:out.append(n%r);n//=r
    return out,n

def variant(index,lane="price"):
    # Interleave singles, pairs, triples, then expand four-way interactions.
    # All feature subsets are visited in each depth; method/window/threshold
    # assignments are lazily enumerated (no enormous Cartesian materialization).
    features=PRICE_FEATURES if lane=="price" else EVENT_FEATURES
    depth=1+index%4; n=index//4
    variants=comb(len(features),depth)
    subset=unrank_combination(len(features),depth,n%variants);n//=variants
    conditions=[]
    for pos in subset:
        if lane=="price":
            (m,w,t,sign),n=mixed(n,(len(METHODS),len(STEPS),len(LEVELS),2))
            conditions.append({"feature":features[pos],"method":METHODS[m],"window":STEPS[w],"threshold":LEVELS[t],"sign":DIRECTIONS[sign]})
        else:
            (t,sign),n=mixed(n,(3,2))
            thresholds={"materiality":(.05,.2,.5),"fund_yoy":(.05,.2,.5),"fund_qoq":(.05,.2,.5),
             "float_ratio":(.1,.3,.6),"debt_equity":(.2,.5,1.),"cash_marketcap":(.05,.15,.3),
             "earnings_yield":(.02,.05,.1),"book_marketcap":(.5,1.,2.),"operating_margin":(.05,.15,.3),
             "fcf_marketcap":(.02,.05,.1),"event_age":(1.,3.,7.),"relative_turnover":(1.5,2.,3.),
             "price_z":(1.,1.5,2.),"price_excess":(.01,.02,.04),"other_event_count":(1.,2.,3.),
             **{k:(.05,.2,.5) for k in ("revenue_yoy","income_yoy","ebitda_yoy","debt_yoy","cash_yoy","fcf_yoy","equity_yoy")},
             "cash_ratio":(.1,.3,.6),"turnover_marketcap":(.001,.01,.05)}
            conditions.append({"feature":features[pos],"method":"raw","window":0,"threshold":thresholds[features[pos]][t],"sign":DIRECTIONS[sign]})
    (mode,h,d),n=mixed(n,(len(MODES) if depth>1 else 1,len(HORIZONS),2))
    r={"lane":lane,"conditions":conditions,"mode":MODES[mode],"horizon":HORIZONS[h],"direction":DIRECTIONS[d],"origin":"grammar"}
    if lane=="event":
        (fam,tier),n=mixed(n,(len(EVENT_FAMILIES)+1,len(TIERS)+1))
        r.update({"family":(EVENT_FAMILIES+("ALL",))[fam],"tier":(TIERS+("ALL",))[tier]})
    if n:raise StopIteration
    # Favor early variation across horizons/direction/feature transformations without
    # altering the full one-to-one enumerator: deterministic permutation per depth.
    r["id"]=recipe_id(r)
    return r

def generated(index,lane):
    # Deterministic exhaustive permutation of each depth space. Search breadth
    # early, rather than lexicographically testing only one transform/horizon.
    depth=1+index%4;rank=index//4
    n=len(PRICE_FEATURES if lane=="price" else EVENT_FEATURES)
    total=comb(n,depth)*(len(METHODS)*len(STEPS)*len(LEVELS)*2 if lane=="price" else 6)**depth*len(HORIZONS)*2*(len(MODES) if depth>1 else 1)
    if lane=="event":total*= (len(EVENT_FAMILIES)+1)*(len(TIERS)+1)
    if rank>=total:raise StopIteration
    multiplier=max(1,int(key(VERSION,lane,depth,"stride"),16)%total)
    while gcd(multiplier,total)!=1:multiplier+=1
    mapped=(rank*multiplier+int(key(VERSION,lane,depth,"offset"),16))%total
    return variant(mapped*4+depth-1,lane)

def mutation(r,kind="reverse_relax",origin="development_failure"):
    child={**r,"conditions":[dict(c) for c in r["conditions"]],"parent":r["id"],"origin":origin}
    # Dedicated mutation threshold namespace disjoint from base levels.
    if kind=="reverse":child["direction"]=-r["direction"]
    elif kind=="horizon":
        child["horizon"]=HORIZONS[(HORIZONS.index(r["horizon"])+1)%len(HORIZONS)]
    elif kind=="method" and r["lane"]=="price":
        child["conditions"][0]["method"]=METHODS[(METHODS.index(r["conditions"][0]["method"])+1)%len(METHODS)]
    elif kind=="reverse_relax":
        child["conditions"][0]["threshold"]=round(r["conditions"][0]["threshold"]*.75,6) if r["lane"]=="event" else (1.25 if r["conditions"][0]["threshold"]>=1.5 else .75)
        child["direction"]=-r["direction"]
    else:return None
    child["id"]=recipe_id(child)
    return child

def init(state):
    return state.setdefault("discovery",{"version":VERSION,"cursor":{"price":0,"event":0},"active":{},"event_active":{},
        "winners":{},"waiting":{},"seen":{},"mutations":[],"counts":{},"cycle":0,"recent":[]})

def count(s,k,n=1):
    s["counts"][k]=s["counts"].get(k,0)+n

def enqueue(s,lane,n):
    made=[]
    for _ in range(n):
        if len(s["seen"])>=MAX_SEEN:
            s["capacity"]="SEEN_CAPACITY_REACHED";break
        target=s["active"] if lane=="price" else s["event_active"]
        if len(target)>=(MAX_ACTIVE if lane=="price" else MAX_EVENT):
            s["capacity"]="ACTIVE_CAPACITY_REACHED";break
        for attempt in range(32):
            if s["mutations"] and attempt==0 and s["cursor"][lane]%3==0 and any(x["lane"]==lane for x in s["mutations"]):
                pos=next(i for i,x in enumerate(s["mutations"]) if x["lane"]==lane);r=s["mutations"].pop(pos)
                count(s,"mutation_generated")
            else:
                try:r=generated(s["cursor"][lane],lane)
                except StopIteration:s["capacity"]="GRAMMAR_EXHAUSTED";return made
                s["cursor"][lane]+=1
            if r["id"] in s["seen"]:continue
            s["seen"][r["id"]]=1;target[r["id"]]={"recipe":r,"created_cycle":s["cycle"],"rounds":0,"stats":{},"symbols":{},"observations":0}
            count(s,lane+"_generated");made.append(r);break
    return made

def safe_div(a,b):return a/b.replace(0,np.nan)
def bank(rows,market,sessions):
    def col(source,i):return pd.Series([source[d][i] if valid(source.get(d)) else np.nan for d in sessions],index=sessions,dtype=float)
    o,h,l,c,v=[col(rows,i) for i in range(5)];m=col(market,3)
    r=c.pct_change(fill_method=None);mr=m.pct_change(fill_method=None);turn=c*v
    ema=lambda a,n:a.ewm(span=n,adjust=False,min_periods=n).mean()
    mean=lambda a,n:a.rolling(n,min_periods=n).mean()
    mid=mean(c,20);sd=c.rolling(20,min_periods=20).std()
    delta=c.diff();up=delta.clip(lower=0);down=-delta.clip(upper=0)
    rs=safe_div(up.ewm(alpha=1/14,adjust=False,min_periods=14).mean(),down.ewm(alpha=1/14,adjust=False,min_periods=14).mean())
    rsi=100-100/(1+rs);rsmin=rsi.rolling(14).min();rsmax=rsi.rolling(14).max()
    tp=(h+l+c)/3;tpavg=mean(tp,20)
    mad=tp.rolling(20).apply(lambda x:np.mean(np.abs(x-x.mean())),raw=True)
    esa=ema(tp,10);wt=ema(safe_div(tp-esa,.015*ema(abs(tp-esa),10)),21)
    tr=pd.concat([(h-l),abs(h-c.shift()),abs(l-c.shift())],axis=1).max(axis=1,skipna=False)
    atr=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    # Causal Supertrend-like trailing band: reset on a gap; no lookahead.
    upper=(h+l)/2+3*atr;lower=(h+l)/2-3*atr;st=np.full(len(c),np.nan)
    u0=l0=np.nan;prev=np.nan;trend=1
    for i,(x,u,b) in enumerate(zip(c,upper,lower)):
        if not all(np.isfinite([x,u,b])):u0=l0=prev=np.nan;continue
        u=u if not np.isfinite(u0) or u<u0 or prev>u0 else u0
        b=b if not np.isfinite(l0) or b>l0 or prev<l0 else l0
        if trend<0 and x>u:trend=1
        elif trend>0 and x<b:trend=-1
        st[i]=b if trend>0 else u;u0,l0,prev=u,b,x
    flow=tp*v;pos=flow.where(tp.diff()>0,0).rolling(14).sum();neg=flow.where(tp.diff()<0,0).rolling(14).sum()
    cmf=safe_div((safe_div(2*c-h-l,h-l)*v).rolling(20).sum(),v.rolling(20).sum())
    a=(h.rolling(9).max()+l.rolling(9).min())/2;b=(h.rolling(26).max()+l.rolling(26).min())/2
    e9,e21,e50,e100=[ema(c,n) for n in (9,21,50,100)]
    values={"ema_stack":safe_div(e9-e21,c)+safe_div(e21-e50,c)+safe_div(e50-e100,c),
      "ema_distance":safe_div(c-e21,e21),"rsi":rsi,"stoch_rsi":safe_div(rsi-rsmin,rsmax-rsmin),
      "bollinger":safe_div(c-mid,sd),"cci":safe_div(tp-tpavg,.015*mad),"wavetrend":wt,
      "ichimoku":safe_div(a-b,c),"supertrend":safe_div(c-pd.Series(st,index=c.index),c),
      "macd":safe_div(ema(c,12)-ema(c,26),c),"atr":safe_div(atr,c),"obv":(np.sign(delta)*v).rolling(20).sum(),
      "mfi":100-100/(1+safe_div(pos,neg)),"cmf":cmf,"vwap_distance":safe_div(c-safe_div((tp*v).rolling(20).sum(),v.rolling(20).sum()),c),
      "momentum":c.pct_change(20,fill_method=None),"relative_momentum":c.pct_change(20,fill_method=None)-m.pct_change(20,fill_method=None),
      "volatility":r.rolling(20).std(),"turnover":turn,"amihud":safe_div(abs(r),turn)*1e6,
      "gap":safe_div(o,c.shift())-1,"range":safe_div(h-l,c),"drawdown":safe_div(c,c.rolling(60).max())-1,"body":safe_div(c-o,h-l)}
    cloud_a=((a+b)/2).shift(26);cloud_b=((h.rolling(52).max()+l.rolling(52).min())/2).shift(26)
    range_hi=h.shift().rolling(20).max();range_lo=l.shift().rolling(20).min()
    values.update({"ichimoku_cloud":safe_div(c-(cloud_a+cloud_b)/2,c),
       "ema_order":np.sign(e9-e21)+np.sign(e21-e50)+np.sign(e50-e100),
       "fib_distance":safe_div(c-(range_hi+range_lo)/2,range_hi-range_lo),
       "fvg":safe_div((l-h.shift(2)).clip(lower=0)-(l.shift(2)-h).clip(lower=0),c),
       "range_break":safe_div(c-range_hi,range_hi),"momentum5":c.pct_change(5,fill_method=None),
       "momentum60":c.pct_change(60,fill_method=None),
       "relative_momentum5":c.pct_change(5,fill_method=None)-m.pct_change(5,fill_method=None)})
    # Require observed candle, benchmark and continuity for all features. No forward-fill.
    continuity=(c.notna()&m.notna()&v.notna()&(v>0)).rolling(100,min_periods=100).sum()==100
    return {k:x.where(continuity).replace([np.inf,-np.inf],np.nan) for k,x in values.items()}

def transform(x,c):
    n=c["window"];method=c["method"];prior=x.shift(1);roll=prior.rolling(n,min_periods=n)
    med=roll.median();avg=roll.mean();scale=roll.std()
    if method=="zscore":return safe_div(x-avg,scale)
    if method=="robust_z":
        mad=roll.apply(lambda a:np.median(np.abs(a-np.median(a))),raw=True)
        return safe_div(x-med,1.4826*mad)
    if method=="percentile":
        # Map empirical rank to [-3,+3]; ties split.
        return x.rolling(n+1,min_periods=n+1).apply(lambda a:6*((np.sum(a[:-1]<a[-1])+.5*np.sum(a[:-1]==a[-1]))/n-.5),raw=True)
    if method=="relative_change":return 10*safe_div(x-x.shift(n),abs(x.shift(n)))
    if method=="median_distance":return 10*safe_div(x-med,abs(med))
    if method=="slope":return 10*safe_div(x-x.shift(n),abs(avg))
    if method=="mean_distance":return 10*safe_div(x-avg,abs(avg))
    if method=="vol_adjusted_change":return safe_div(x-x.shift(n),scale*np.sqrt(n))
    raise ValueError("unknown transform")

def combine(scores,mode):
    matrix=np.asarray(scores,dtype=float)
    if mode=="all":return np.all(matrix>=1,axis=0)
    if mode=="any":return np.any(matrix>=1,axis=0)
    if mode=="majority":return np.sum(matrix>=1,axis=0)>len(matrix)/2
    if mode=="mean_score":return np.mean(matrix,axis=0)>=1
    raise ValueError("mode")

def price_masks(recipes,rows,market,sessions):
    features=bank(rows,market,sessions);cache={};result={}
    for r in recipes:
        eligible=np.ones(len(sessions),dtype=bool);scores=[]
        for c in r["conditions"]:
            k=(c["feature"],c["method"],c["window"])
            if k not in cache:cache[k]=transform(features[k[0]],c).to_numpy()
            x=cache[k];good=np.isfinite(x);eligible &=good;scores.append(c["sign"]*x/c["threshold"])
        result[r["id"]]=(eligible,eligible&combine(scores,r.get("mode","all")))
    return result

def evaluate(state,series,market,sessions,selected,cutoffs,start,end,split):
    s=init(state);s["cycle"]+=1;receipts=[];started=monotonic()
    budget=int(s.get("price_budget",BUDGET));new=enqueue(s,"price",budget)+enqueue(s,"event",2)
    for r in new:receipts.append({"status":"GENERATED_NOT_YET_TESTED","recipe":r})
    end=sessions[-1];start=(date.fromisoformat(end)-timedelta(days=730)).isoformat()
    split=(date.fromisoformat(end)-timedelta(days=180)).isoformat()
    for v in s["active"].values():v.setdefault("window",[start,end,split])
    # Retest data-starved candidates explicitly on new cohorts; no old statistics
    # double-counted. One retry FIFO per cycle, with prior attempt receipt retained.
    if s["waiting"] and len(s["active"])<MAX_ACTIVE:
        rid=min(s["waiting"],key=lambda k:s["waiting"][k].get("last_attempt_cycle",0));item=s["waiting"].pop(rid)
        item["rounds"]=0;s["active"][rid]=item
        count(s,"waiting_reopened")
    if s.get("deferred") and len(s["active"])<MAX_ACTIVE and s["cycle"]%5==0:
        rid=next(iter(s["deferred"]));r=s["deferred"].pop(rid)
        s["active"][rid]={"recipe":r,"created_cycle":s["cycle"],"rounds":0,"stats":{},"symbols":{},"observations":0,"window":[start,end,split]}
        count(s,"deferred_reopened_new_window")
    items=s["active"];recipes=[v["recipe"] for v in items.values()]
    for sym in selected:
        rows=series.get(sym)
        if not rows or not recipes:continue
        targets=[v for v in items.values() if sym not in v["symbols"]]
        if not targets:continue
        masks=price_masks([v["recipe"] for v in targets],rows,market,sessions)
        # A single prior liquidity calculation per issuer/day.
        liquid=np.zeros(len(sessions),dtype=bool)
        turnover=pd.Series([rows[d][3]*rows[d][4] if valid(rows.get(d)) else np.nan for d in sessions]).shift(1).rolling(60,min_periods=48).median().to_numpy()
        for i,d in enumerate(sessions):
            liquid[i]=d in cutoffs and np.isfinite(turnover[i]) and turnover[i]<=cutoffs[d]
        for v in targets:
            r=v["recipe"];a,b,frozen_split=v["window"]; in_window=np.array([a<=d<=b for d in sessions]); good,matched=masks[r["id"]]; available=good & liquid & in_window
            if not np.any(available):continue
            v["symbols"][sym]=1;v["observations"]+=int(available.sum());last=-1
            for i in np.flatnonzero(matched&liquid&in_window):
                i=int(i);d=sessions[i];j=i+r["horizon"]
                group="issuer_holdout" if cohort(sym)=="issuer_holdout" else ("time_holdout" if d>=frozen_split else "development")
                if i<=last or j>=len(sessions) or sessions[j]>b or (group=="development" and sessions[j]>=frozen_split):continue
                last=j
                add(v["stats"],r["id"],group,sym,d,window(rows,market,sessions,i+1,r["horizon"]),r["direction"])
    for rid,v in list(items.items()):
        v["rounds"]+=1
        if v["rounds"]<ROUNDS:continue
        r=v["recipe"];results={k:summary(x,k) for k,x in v["stats"].get(rid,{}).items()}
        dev=results.get("development",{}).get("status","INSUFFICIENT")
        checks=[results.get(k,{}).get("status","INSUFFICIENT") for k in ("time_holdout","issuer_holdout")]
        status="WAITING_DATA" if dev=="INSUFFICIENT" else ("DEVELOPMENT_NO_PASS" if dev=="NO_PASS" else ("MIXED_HOLDOUT" if "NO_PASS" in checks else ("HISTORICAL_ALL_PASS" if all(x=="BROAD_SAMPLE_POSITIVE_SCREEN_ONLY" for x in checks) else "FORWARD_WAITING_HOLDOUT")))
        count(s,"historical_windows_completed")
        if v["observations"]:count(s,"historical_candidates_with_observations")
        if status in ("HISTORICAL_ALL_PASS","FORWARD_WAITING_HOLDOUT"):
            if len(s["winners"])<MAX_WINNERS:s["winners"][rid]=r;count(s,"forward_admitted")
            else:status="POSITIVE_CAPACITY_WAIT";s["capacity"]="FORWARD_CAPACITY_REACHED";s.setdefault("positive_wait",{})[rid]=r
        if status=="WAITING_DATA" and len(s["waiting"])<MAX_WAITING and (date.fromisoformat(end)-date.fromisoformat(v["window"][1])).days<90:
            # Keep evidence, and only new symbols may add results on reopening.
            v["last_attempt_cycle"]=s["cycle"];s["waiting"][rid]=v
        elif status=="WAITING_DATA":
            status="WAITING_DATA_ARCHIVED"
            deferred=s.setdefault("deferred",{})
            deferred[rid]=r
        if dev in ("NO_PASS","BROAD_SAMPLE_POSITIVE_SCREEN_ONLY"):
            # Only development evidence determines whether/how to generate children;
            # holdout outcomes never select a parameter change.
            for kind in ("reverse","horizon","method","reverse_relax"):
                child=mutation(r,kind,"development_failure" if dev=="NO_PASS" else "development_positive")
                if child and child["id"] not in s["seen"] and len(s["mutations"])<MAX_MUTATIONS and all(x["id"]!=child["id"] for x in s["mutations"]):s["mutations"].append(child)
        evidence={"status":status,"recipe":r,"sample_symbols":len(v["symbols"]),"eligible_symbol_sessions":v["observations"],"window":v["window"],"results":results}
        receipts.append(evidence);s["recent"].append(evidence);s["recent"]=s["recent"][-24:]
        del items[rid]
    # Event recipes track real observations, not fake historical fundamentals.
    # Keep a bounded live window and archive definitions that receive no coverage.
    for rid,v in list(s["event_active"].items()):
        if s["cycle"]-v["created_cycle"]>=45:
            receipts.append({"recipe":v["recipe"],"status":"EVENT_WINDOW_CLOSED_RESEARCH_ONLY",
                             "observed_matches":v.get("observations",0)})
            count(s,"event_windows_archived")
            # Keep sparse/positive event rules in the revisit queue. If mature
            # measured forward evidence is negative, explore alternative recipes.
            r=v["recipe"]; name="price:discovery:"+rid
            from fsi_validation import stats
            results=[summary(x,b) for b,x in state.get("forward_stats",{}).get(name,{}).items()]
            receipts[-1]["forward_block_summaries"]=results
            mature=[x for x in results if x.get("status")!="INSUFFICIENT"]
            if mature and all(x.get("status")=="NO_PASS" for x in mature):
                for kind in ("reverse","horizon","reverse_relax"):
                    child=mutation(r,kind)
                    if child and child["id"] not in s["seen"] and len(s["mutations"])<MAX_MUTATIONS and all(x["id"]!=child["id"] for x in s["mutations"]):s["mutations"].append(child)
            else:s.setdefault("event_waiting",{})[rid]=r
            del s["event_active"][rid]
    if s.get("event_waiting") and len(s["event_active"])<MAX_EVENT and s["cycle"]%3==0:
        rid=next(iter(s["event_waiting"]));r=s["event_waiting"].pop(rid)
        s["event_active"][rid]={"recipe":r,"created_cycle":s["cycle"],"rounds":0,"stats":{},"symbols":{},"observations":0}
        count(s,"event_waiting_reopened")
    elapsed=monotonic()-started
    s["last_compute_seconds"]=round(elapsed,3)
    if len(selected)>=20:
        s["price_budget"]=min(8,budget+1) if elapsed<15 and len(s["active"])<MAX_ACTIVE-8 else max(2,budget-1) if elapsed>45 else budget
    return receipts

def event_values(e,f,snapshot,all_events):
    x={"materiality":e.get("materiality"),"event_age":None,"relative_turnover":f.get("turnover_ratio") if f else None,
       "price_z":f.get("z") if f else None,"price_excess":f.get("excess") if f else None,
       "other_event_count":len({v["family"] for v in all_events if v["symbol"]==e["symbol"]})-1}
    from fsi_engine import clock,finite
    x["event_age"]=(clock(e["first_seen"])-clock(e["published_at"])).total_seconds()/86400
    m=snapshot.get("metrics",{});t=snapshot.get("structure",{})
    def val(k):return m.get(k,{}).get("value")
    def div(a,b):return a/b if finite(a) and finite(b) and b>0 else None
    y=[v.get("yoy") for v in m.values() if finite(v.get("yoy"))];q=[v.get("qoq") for v in m.values() if finite(v.get("qoq"))]
    x.update({"fund_yoy":max(y,key=abs) if y else None,"fund_qoq":max(q,key=abs) if q else None,
              "float_ratio":div(t.get("floatShares"),t.get("sharesOutstanding")),"debt_equity":div(val("debt"),val("equity")),
              "cash_marketcap":div(val("cash"),t.get("marketCap")),"earnings_yield":div(1.,t.get("trailingPE")),
              "book_marketcap":div(val("equity"),t.get("marketCap")),"operating_margin":div(val("operating_income"),val("revenue")),
              "fcf_marketcap":div(val("free_cash_flow"),t.get("marketCap")),
              "cash_ratio":div(val("cash"),val("debt")),
              "turnover_marketcap":div(f.get("turnover") if f else None,t.get("marketCap"))})
    for short,metric in (("revenue","revenue"),("income","net_income"),("ebitda","ebitda"),("debt","debt"),("cash","cash"),("fcf","free_cash_flow"),("equity","equity")):
        x[short+"_yoy"]=m.get(metric,{}).get("yoy")
    return x

def event_matches(r,e,values):
    from fsi_engine import finite
    if r["family"] not in ("ALL",e["family"]) or r["tier"] not in ("ALL",e["tier"]):return False
    signed={"fund_yoy","fund_qoq","price_z","price_excess","earnings_yield","operating_margin","fcf_marketcap"}|{f for f in EVENT_FEATURES if f.endswith("_yoy")}
    scores=[]
    for c in r["conditions"]:
        x=values.get(c["feature"])
        if not finite(x):return False
        t=c["threshold"]
        scores.append(x/t if c["sign"]>0 else (-x/t if c["feature"] in signed else 2-x/t))
    return bool(combine(scores,r.get("mode","all")))

def attach_event(state,e,f,p,events,today,snapshot_override=None):
    s=init(state);sym=e["symbol"]
    snapshot=snapshot_override if snapshot_override is not None else (state.get("snapshots",{}).get(sym,{}) if state.get("coverage",{}).get(sym,{}).get("last_fundamental")==today else {})
    values=event_values(e,f,snapshot,events)
    matches=[]
    for rid,v in s["event_active"].items():
        r=v["recipe"]
        if event_matches(r,e,values):
            matches.append({"id":"discovery:"+rid,"horizon":r["horizon"],"direction":r["direction"]})
            v["observations"]+=1;count(s,"event_signal_observations")
    if matches:
        p.setdefault("price_rules",[]).extend(matches)
        p["horizons"]=sorted(set(p["horizons"])|{r["horizon"] for r in matches})
    return matches

def forward_price(state,series,market,sessions,sym):
    s=init(state);pool=list(s["winners"].values())+list(s.get("positive_wait",{}).values())
    offset=(s["cycle"]*MAX_WINNERS)%len(pool) if pool else 0
    recipes=[pool[(offset+i)%len(pool)] for i in range(min(MAX_WINNERS,len(pool)))]
    if not recipes or sym not in series:return []
    masks=price_masks(recipes,series[sym],market,sessions)
    return [("discovery:"+r["id"],r) for r in recipes if masks[r["id"]][1][-1]]

def overview(state):
    s=init(state)
    return {"version":VERSION,"cycle":s["cycle"],"next_price_budget":s.get("price_budget",BUDGET),"last_compute_seconds":s.get("last_compute_seconds"),"counts":s["counts"],"frontier":s["cursor"],
        "active_price":len(s["active"]),"active_event":len(s["event_active"]),"forward_price":len(s["winners"]),
        "waiting":len(s["waiting"]),"deferred":len(s.get("deferred",{})),"event_waiting":len(s.get("event_waiting",{})),"positive_capacity_wait":len(s.get("positive_wait",{})),"mutation_queue":len(s["mutations"]),"unique_recipes":len(s["seen"]),
        "price_feature_count":len(PRICE_FEATURES),"event_feature_count":len(EVENT_FEATURES),"methods":list(METHODS),"combination_modes":list(MODES),
        "capacity_status":s.get("capacity","READY"),"recent":s["recent"],"trade_authorized":False}
