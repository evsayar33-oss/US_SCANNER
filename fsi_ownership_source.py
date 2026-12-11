"""Optional SEC structured ownership documents, isolated from the core SEC client."""
from datetime import timedelta
import re
from xml.etree import ElementTree as ET
from fsi_engine import clock,finite

def number(x):
    try:
        n=float(str(x).replace(",","").strip().rstrip("%"))
        return n if finite(n) and n>=0 else None
    except (ValueError,TypeError):return None

def parse_xml(text,form):
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():raise ValueError("XML_DTD")
    root=ET.fromstring(text)
    for e in root.iter():e.tag=e.tag.split("}")[-1]
    values={}
    if form=="4":
        # Do not aggregate multiple reporting owners or derivative awards.
        buys=[];sales=[]
        for tx in root.findall(".//nonDerivativeTransaction"):
            code=tx.findtext("transactionCoding/transactionCode")
            shares=number(tx.findtext("transactionAmounts/transactionShares/value"))
            direct=tx.findtext("ownershipNature/directOrIndirectOwnership/value")
            if shares is not None and direct=="D":
                if code=="P":buys.append(shares)
                elif code=="S":sales.append(shares)
        if buys:values["buy_shares"]=max(buys)
        if sales:values["sell_shares"]=max(sales)
    else:
        percentages=[number(e.text) for e in root.iter() if e.tag in ("percentOfClass","percentOfClassRepresented","percentOfClassRepresentedByAmountInRow11","percentOfClassRepresentedByAmountInRow9")]
        p=[x for x in percentages if x is not None and x<=100]
        if p:values["largest_reported_owner"]=max(p)/100
    return values

def collect(sec,state,events,now,budget=4):
    now=clock(now);s=state.setdefault("ownership_sec_source",{"seen":{},"status":"NOT_ATTEMPTED"})
    until=s.get("cooldown_until")
    if until and clock(until)>now:return [v for v in s.get("records_cache",{}).values() if now-clock(v["observed_at"])<=timedelta(days=14)],s
    if not sec.ready:return [],s
    seen=s["seen"]; cache=s.setdefault("records_cache",{})
    for k,v in list(cache.items()):
        if now-clock(v["observed_at"])>timedelta(days=14):del cache[k]
    for k,v in list(seen.items()):
        if now-clock(v)>timedelta(days=45):del seen[k]
    candidates=[]
    for e in events:
        form=e.get("form","")
        if form=="4/A":continue # amended transactions are not new purchases/sales
        form=form.removesuffix("/A")
        if form not in ("4","SCHEDULE 13D","SCHEDULE 13G","SC 13D","SC 13G"):continue
        if not timedelta(0)<=now-clock(e["published_at"])<=timedelta(days=14):continue
        acc=e.get("accession","");doc=e.get("primary_document","").split("/")[-1]
        if acc in seen or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.xml",doc,re.I):continue
        candidates.append((e,form,acc,doc))
    rows=[];errors={};attempts=0
    for e,form,acc,doc in sorted(candidates,key=lambda v:v[0]["published_at"],reverse=True):
        if attempts>=budget or sec.blocked:break
        if acc in seen:continue
        attempts+=1
        try:
            url=f"https://www.sec.gov/Archives/edgar/data/{int(e['cik'])}/{acc.replace('-','')}/{doc}"
            vals=parse_xml(sec.get(url,as_text=True),form)
            seen[acc]=now.isoformat()
            if vals:cache[acc]={"symbol":e["symbol"],"source":"SEC_FORM4" if form=="4" else "SEC_13DG","values":vals,"id":acc,"observed_at":now.isoformat()}
        except Exception as exc:
            k=type(exc).__name__;errors[k]=errors.get(k,0)+1
            if sec.blocked:s["cooldown_until"]=(now+timedelta(days=1)).isoformat()
    rows=list(cache.values())
    s.update(status="PARTIAL_OR_UNAVAILABLE" if errors else "READY" if attempts else "NO_NEW_DOCUMENTS",attempts=attempts,records=len(rows),errors=errors)
    return rows,s
