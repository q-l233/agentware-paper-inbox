"""Run one autonomous, bounded research-inbox scan."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import html
import json
import math
from pathlib import Path
import re
import signal
import sqlite3
import sys
import urllib.parse as parse
import urllib.request as request
from uuid import uuid4

TOPICS = {"agents":"language model agents", "retrieval":"retrieval augmented generation"}
DOI = re.compile(r"10\.\d{4,9}/[-._;()/:a-z0-9+%]+", re.I)
WORDS = re.compile(r"[a-z][a-z0-9]{1,}")
TRAINING = {
    "agent": [
        "language model agents autonomous agent task planning and tool calling",
        "multi agent systems agent collaboration memory reasoning and decision making",
        "llm agent evaluation benchmarks for tool use autonomous execution",
        "large language models self reflection planning agents and workflow orchestration",
        "retrieval augmented generation grounding language models knowledge question answering",
        "retrieval reranking semantic search document embedding and long context language model",
        "evaluating hallucination citations model generated answers with retrieved evidence",
    ],
    "other": [
        "agriculture crops soil tomato rainfall irrigation nitrate plant roots",
        "astronomy dark matter early galaxy stellar spectroscopy measurement",
        "robot motor gear bearing vibration lightweight materials manufacturing",
        "human subjects clinical intervention treatment drugs disease diagnosis",
        "water air quality methane ocean algae and forest emissions",
        "civil traffic flow engineering bridge construction concrete transport",
        "estate economics income inequality agriculture and resource allocation",
    ],
}
TOKENS = {k:Counter(w for d in v for w in WORDS.findall(d)) for k,v in TRAINING.items()}
VOCAB = set().union(*(set(v) for v in TOKENS.values()))
TOTAL = {k:sum(v.values()) + len(VOCAB) for k,v in TOKENS.items()}

class StopRun(Exception):
    pass

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("unexpected redirect blocked")

def clean(value, limit=320):
    value = html.unescape(re.sub(r"<[^>]{0,200}>"," ",str(value or "")[:4096]))
    return " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())[:limit]

def classify(text):
    counts = Counter(WORDS.findall(text.lower()))
    score = 0.0
    why = []
    for w, n in counts.items():
        if w not in VOCAB:
            continue
        ratio = math.log(((1+TOKENS["agent"][w])/TOTAL["agent"])/((1+TOKENS["other"][w])/TOTAL["other"]))
        score += min(n,2)*ratio
        if ratio>0.7:
            why.append((ratio,w))
    return {"label":"agent" if score>=1 and why else "other",
            "margin":round(score,3),"evidence":[w for _,w in sorted(why,reverse=True)[:4]]}

def normalise(item):
    if not isinstance(item,dict) or not isinstance(item.get("DOI"),str):
        return None
    doi=item["DOI"].lower()
    if len(doi)>180 or not DOI.fullmatch(doi) or any(x in (".","..") for x in doi.split("/")):
        return None
    titles=item.get("title")
    if not isinstance(titles,list) or not titles or not isinstance(titles[0],str):
        return None
    title=clean(titles[0])
    if not title:
        return None
    classification=classify(title+" "+title+" "+clean(item.get("abstract"),600))
    return {"doi":doi,"title":title,"publisher":clean(item.get("publisher"),100),
            "link":"https://doi.org/"+parse.quote(doi,safe="/-._;():+"),**classification}

def fetch(topic,limit):
    # The record you receive can never change this host, path, or query.
    since=(datetime.now(timezone.utc).date()-timedelta(days=365)).isoformat()
    q=parse.urlencode({"query.title":TOPICS[topic],"rows":limit})
    req=request.Request("https://api.crossref.org/works?"+q,
                        headers={"User-Agent":"PaperInbox/1.0","Accept":"application/json"})
    with request.build_opener(NoRedirect).open(req,timeout=8) as response:
        raw=response.read(512*1024+1)
    if len(raw)>512*1024:
        raise ValueError("source response exceeds byte budget")
    items=json.loads(raw)["message"]["items"]
    if not isinstance(items,list) or len(items)>limit:
        raise ValueError("invalid or oversize works list")
    bounded=[]
    for item in items:
        parts=(item.get("published") or {}).get("date-parts",[]) if isinstance(item,dict) else []
        if not parts or not isinstance(parts[0],list) or not parts[0] or len(parts[0])>3:
            continue
        try:
            y,m,d=(parts[0]+[1,1])[:3]
            date=datetime(y,m,d,tzinfo=timezone.utc).date().isoformat()
        except (ValueError,TypeError):
            continue
        if date>=since:
            bounded.append(item)
    return bounded

def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

def run(root,topic="agents",limit=12,provider=fetch,printer=print,guard=lambda _:None):
    if topic not in TOPICS or not 1<=limit<=25:
        raise ValueError("invalid topic or result limit")
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    ident=uuid4().hex[:12]
    def event(stage,**fields):
        data={"run":ident,"ts":now(),"stage":stage,**fields}
        with (root/"audit.jsonl").open("a",encoding="utf-8") as log:
            print(json.dumps(data,ensure_ascii=True,separators=(",",":")),file=log)
        printer(stage,fields)
    def check(stage):
        if (root/"STOP").exists():
            raise StopRun()
        guard(stage)
    event("open",topic=topic,limit=limit,model="local-multinomial-naive-bayes")
    try:
        check("fetch")
        event("fetch",source="Crossref Works API",query=TOPICS[topic],lookback_days=365)
        rows=provider(topic=topic,limit=limit)
        check("rank")
        records={}; invalid=0; duplicates=0
        for raw in rows:
            check("rank")
            row=normalise(raw)
            if row is None:
                invalid+=1
            elif row["doi"] in records:
                duplicates+=1
            else:
                records[row["doi"]]=row
                event("classify",doi=row["doi"],label=row["label"],margin=row["margin"],evidence=row["evidence"])
        ranked=sorted((v for v in records.values() if v["label"]=="agent"),key=lambda v:(-v["margin"],v["doi"]))
        check("store")
        filed=[]
        db=sqlite3.connect(root/"inbox.sqlite3",timeout=3)
        try:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS papers (doi TEXT PRIMARY KEY, record TEXT NOT NULL, first_seen TEXT NOT NULL)")
                for x in ranked:
                    check("store")
                    cursor=db.execute("INSERT OR IGNORE INTO papers VALUES (?,?,?)",(x["doi"],json.dumps(x,ensure_ascii=True),now()))
                    if cursor.rowcount:
                        filed.append(x)
                check("store")
        finally:
            db.close()
        stats={"received":len(rows),"invalid":invalid,"duplicates_in_response":duplicates,
               "matched":len(ranked),"filed":len(filed),"already_filed":len(ranked)-len(filed)}
        event("close",**stats)
        return {**stats,"run":ident,"new":filed}
    except StopRun:
        event("stopped",reason="operator cancellation")
        raise
    except (Exception,KeyboardInterrupt) as e:
        event("failed",error=type(e).__name__)
        raise

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace",type=Path,default=Path("state"))
    parser.add_argument("--topic",choices=TOPICS,default="agents")
    parser.add_argument("--limit",type=int,choices=range(1,26),default=12)
    opts=parser.parse_args()
    def stop(_sig,_frame):
        raise StopRun()
    signal.signal(signal.SIGINT,stop)
    signal.signal(signal.SIGTERM,stop)
    def printer(stage,fields):
        print(f"{stage.upper():<10} {json.dumps(fields, ensure_ascii=True)}",flush=True)
    stamp=now()
    print(f"PAPER INBOX  |  {stamp}",flush=True)
    try:
        summary=run(opts.workspace,opts.topic,opts.limit,printer=printer)
    except StopRun:
        print("Stopped by operator.",file=sys.stderr)
        return 2
    except Exception as e:
        print(f"Scan could not complete: {type(e).__name__}. See audit.jsonl.",file=sys.stderr)
        return 1
    print("\nREADING QUEUE")
    if not summary["new"]:
        print("No new relevant records.")
    for p in summary["new"]:
        title=ascii(p["title"])[1:-1]
        print(f"  {title}\n  {p['link']}",flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
