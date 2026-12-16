"""Notify only new evidence or a sustained operational incident; never log credentials."""
import json,os,sys
from pathlib import Path
from urllib.request import Request,urlopen
from fsi_engine import key

def notification(report,state):
    positive=sorted(report.get("forward_repeated_candidates_research_only",[]))
    health=report.get("disclosure_status","")
    critical=[]
    if report.get("status")=="PARTIAL_OR_STALE":critical.append("PRICE_COHORT")
    if health in ("SEC_SOURCE_UNAVAILABLE","SEC_PARTIAL","SEC_CORE_COOLDOWN"):critical.append("SEC_FEED")
    previous=state.setdefault("notice",{})
    incident=key(critical) if critical else None
    previous["streak"]=previous.get("streak",0)+1 if incident and incident==previous.get("incident") else int(bool(incident))
    previous["incident"]=incident
    if previous["streak"]<2:critical=[]
    digest=key(positive,critical)
    if not positive and not critical:
        previous["sent"]=None
        return None
    if digest==previous.get("sent"):return None
    text="US FSI | Araştırma (işlem izni yok)\n"
    if positive:text+=f"Tekrarlanan ileri araştırma adayları: {len(positive)}\n"
    if critical:text+="İki ardışık çalışma sorunu: "+", ".join(critical)+"\n"
    if "PRICE_COHORT" in critical:
        if report.get("benchmark_ready") is False:
            text+="Referans endeks kapanışı doğrulanamadı.\n"
        coverage=report.get("price_coverage") or {}
        asked,verified=coverage.get("core_requested"),coverage.get("core_verified")
        if type(asked) is int and type(verified) is int and 0<=verified<=asked and asked>0:
            text+=f"Doğrulanan hisse fiyatları: {verified}/{asked} (%{100*verified/asked:.1f}).\n"
        text+="Eksik veri, negatif araştırma sonucu değildir.\n"
    text+="https://github.com/evsayar33-oss/US_SCANNER/tree/fsi-state"
    return digest,text

def main():
    directory=Path(sys.argv[1]);sp=directory/"state.json";rp=directory/"latest.json"
    state=json.loads(sp.read_text());report=json.loads(rp.read_text())
    token=os.getenv("TELEGRAM_BOT_TOKEN","");chat=os.getenv("TELEGRAM_CHAT_ID","")
    if not token or not chat:
        report["telegram_status"]="NOT_CONFIGURED"
    else:
        result=notification(report,state)
        report["telegram_status"]="NO_NEW_QUALIFYING_EVENT"
        if result:
            digest,text=result
            try:
                if not token.replace(":","").replace("-","").replace("_","").isalnum():raise ValueError("token")
                data=json.dumps({"chat_id":chat,"text":text,"disable_web_page_preview":True}).encode()
                with urlopen(Request("https://api.telegram.org/bot"+token+"/sendMessage",data=data,headers={"Content-Type":"application/json"}),timeout=15) as response:
                    ok=json.loads(response.read(65536)).get("ok")
                if not ok:raise ValueError("delivery rejected")
                state["notice"]["sent"]=digest;report["telegram_status"]="SENT"
            except Exception:report["telegram_status"]="DELIVERY_FAILED_RETRY_NEXT_CYCLE"
    from fsi import persist
    persist(sp,state);persist(rp,report)

if __name__=="__main__":main()
