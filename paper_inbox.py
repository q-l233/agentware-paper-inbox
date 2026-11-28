"""Run one autonomous, bounded research-inbox scan."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
import html
import json
import math
import os
from pathlib import Path
import re
import signal
import sqlite3
import stat
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
import urllib.parse as parse
import urllib.request as request
from uuid import uuid4

TOPICS = {"agents":"language model agents", "retrieval":"retrieval augmented generation"}
DOI = re.compile(r"10\.\d{4,9}/[-._;()/:a-z0-9+%]+", re.I)
WORDS = re.compile(r"[a-z][a-z0-9]{1,}")
SIGNALS = {
    "agents": re.compile(r"\b(?:llm|large language model|language model|generative ai|foundation model)s?\b.{0,70}\b(?:agent|agentic|tool use|tool call\w*)s?\b|\b(?:agent|agentic|tool use|tool call\w*)s?\b.{0,70}\b(?:llm|large language model|language model|foundation model)s?\b|\b(?:multi agent|autonomous agent|agentic workflow|tool using agent|agent benchmark)\w*"),
    "retrieval": re.compile(r"\b(?:retrieval augmented|retrieval grounding|retrieval for language model|grounded generation|rag (?:pipeline|system|evaluation)|(?:retrieval|retriever|rerank\w*)[^.]{0,65}(?:language model|llm|grounded answer|generation))\b"),
}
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

def classify(text,topic=None):
    clean_text=" ".join(WORDS.findall(text.lower()))
    counts = Counter(clean_text.split())
    score = 0.0
    why = []
    for w, n in counts.items():
        if w not in VOCAB:
            continue
        ratio = math.log(((1+TOKENS["agent"][w])/TOTAL["agent"])/((1+TOKENS["other"][w])/TOTAL["other"]))
        score += min(n,2)*ratio
        if ratio>0.7:
            why.append((ratio,w))
    signal=SIGNALS[topic].search(clean_text) if topic is not None else None
    match=bool(signal and score>=0) if topic is not None else bool(score>=1 and why)
    return {"label":"agent" if match else "other","margin":round(score+(2 if signal else 0),3),
            "evidence":[w for _,w in sorted(why,reverse=True)[:4]],"topic_match":bool(signal)}

def normalise(item,topic=None):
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
    classification=classify(title+" "+title+" "+clean(item.get("abstract"),600),topic)
    return {"doi":doi,"title":title,"publisher":clean(item.get("publisher"),100),
            "link":"https://doi.org/"+parse.quote(doi,safe="/-._;():+"),**classification}

def decode_works(raw,limit,today=None):
    if len(raw)>512*1024:
        raise ValueError("source response exceeds byte budget")
    envelope=json.loads(raw)
    container=envelope.get("message") if isinstance(envelope,dict) else None
    items=container.get("items") if isinstance(container,dict) else None
    if not isinstance(items,list) or len(items)>limit:
        raise ValueError("invalid or oversize works list")
    today=today or datetime.now(timezone.utc).date()
    since=today-timedelta(days=365)
    bounded=[]
    for item in items:
        pub=item.get("published") if isinstance(item,dict) else None
        parts=pub.get("date-parts") if isinstance(pub,dict) else None
        if not isinstance(parts,list) or not parts or not isinstance(parts[0],list) or not 1<=len(parts[0])<=3:
            continue
        try:
            y,m,d=(parts[0]+[1,1])[:3]
            publication=datetime(y,m,d,tzinfo=timezone.utc).date()
        except (ValueError,TypeError,OverflowError):
            continue
        if since<=publication<=today:
            bounded.append(item)
    return bounded

def fetch(topic,limit,notify=lambda *_a,**_k:None,guard=lambda _:None):
    # The reply cannot change the fixed host or path.
    q=parse.urlencode({"query.title":TOPICS[topic],"rows":limit})
    req=request.Request("https://api.crossref.org/works?"+q,
                        headers={"User-Agent":"PaperInbox/1.1","Accept":"application/json"})
    opener=request.build_opener(NoRedirect)
    deadline=time.monotonic()+13
    for attempt in range(1,3):
        guard("fetch")
        try:
            with opener.open(req,timeout=min(6,max(.25,deadline-time.monotonic()))) as response:
                raw=response.read(512*1024+1)
            return decode_works(raw,limit)
        except HTTPError as e:
            status, retry=e.code,(e.headers or {}).get("Retry-After","")
            e.close()
            if status not in (429,500,502,503,504) or attempt==2:
                raise
            if retry and (not retry.isdecimal() or len(retry)>2 or int(retry)>2):
                raise
            delay=int(retry) if retry else .75
        except (URLError,TimeoutError) as e:
            if attempt==2 or (isinstance(e,URLError) and not isinstance(e.reason,TimeoutError)):
                raise
            status,delay="timeout",.75
        if time.monotonic()+delay>=deadline:
            raise TimeoutError("retry would exceed the scan budget")
        notify("retry",status=status,delay_s=delay)
        until=time.monotonic()+delay
        while time.monotonic()<until:
            guard("retry_wait"); time.sleep(min(.1,max(0,until-time.monotonic())))
    raise RuntimeError("unexpected retry exhaustion")

def markdown_for(topic,filed):
    lines=["# Paper Inbox reading brief","",f"Topic: {topic}",""]
    for row in filed:
        # Escape markdown syntax; never create an executable link from a title.
        caption=re.sub(r"([\\`*_[\]<>])",r"\\\1",row["title"])
        lines.extend([f"- {caption}",f"  - DOI: {row['link']}",
                      f"  - Match evidence: {', '.join(row['evidence']) or 'topic phrase'}"])
    return "\n".join(lines)+"\n"

def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

def publish_brief(root, ident, body, guard=lambda _:None):
    """Publish a complete derivative without replacing any existing file."""
    target=root/f"brief-{ident}.md"
    blob=body.encode("utf-8")
    fd, name=tempfile.mkstemp(prefix=".brief-",suffix=".tmp",dir=root)
    temporary=Path(name)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        guard("publish_brief")
        try:
            os.link(temporary,target)
        except FileExistsError:
            # Identical regular files make recovery idempotent. Do not follow
            # a symlink or block on a non-regular target in the workspace.
            if target.is_symlink():
                raise
            flags=os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0)
            with os.fdopen(os.open(target,flags),"rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode) or f.read(len(blob)+1)!=blob:
                    raise FileExistsError(f"will not replace {target.name}")
        return target
    finally:
        temporary.unlink(missing_ok=True)

def export_brief(root, ident):
    """Recover one committed Markdown body without refetching or refiling."""
    if not re.fullmatch(r"[0-9a-f]{12}",ident):
        raise ValueError("invalid run ID")
    root=Path(root)
    uri=(root/"inbox.sqlite3").absolute().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True,timeout=3)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='briefs'").fetchone():
            raise LookupError("no stored reading briefs")
        row=db.execute("SELECT body FROM briefs WHERE run_id=?",(ident,)).fetchone()
    if row is None:
        raise LookupError("no reading brief for that run")
    return publish_brief(root,ident,row[0])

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
        event("fetch",source="Crossref Works API" if provider is fetch else "local replay fixture",query=TOPICS[topic],lookback_days=365)
        rows=fetch(topic,limit,notify=event,guard=check) if provider is fetch else provider(topic=topic,limit=limit)
        check("rank")
        records={}; invalid=0; duplicates=0
        for raw in rows:
            check("rank")
            row=normalise(raw,topic)
            if row is None:
                invalid+=1
            elif row["doi"] in records:
                duplicates+=1
            else:
                records[row["doi"]]=row
                event("classify",doi=row["doi"],label=row["label"],margin=row["margin"],evidence=row["evidence"])
        ranked=sorted((v for v in records.values() if v["label"]=="agent"),key=lambda v:(-v["margin"],v["doi"]))
        check("store")
        filed=[]; cached_brief=None; brief_path=None
        db=sqlite3.connect(root/"inbox.sqlite3",timeout=3)
        try:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS papers (doi TEXT PRIMARY KEY, record TEXT NOT NULL, first_seen TEXT NOT NULL)")
                for x in ranked:
                    check("store")
                    cursor=db.execute("INSERT OR IGNORE INTO papers VALUES (?,?,?)",(x["doi"],json.dumps(x,ensure_ascii=True),now()))
                    if cursor.rowcount:
                        filed.append(x)
                if filed:
                    cached_brief=markdown_for(topic,filed)
                    db.execute("CREATE TABLE IF NOT EXISTS briefs (run_id TEXT PRIMARY KEY, body TEXT NOT NULL)")
                    db.execute("INSERT INTO briefs VALUES (?,?)",(ident,cached_brief))
                check("store")
        finally:
            db.close()
        if cached_brief:
            try:
                brief_path=publish_brief(root,ident,cached_brief,guard=check)
                event("brief",file=brief_path.name)
            except OSError as e:
                event("brief_export_failed",error=type(e).__name__,preserved_in_database=True)
        stats={"received":len(rows),"invalid":invalid,"duplicates_in_response":duplicates,
               "matched":len(ranked),"filed":len(filed),"already_filed":len(ranked)-len(filed)}
        event("close",**stats)
        return {**stats,"run":ident,"new":filed,"brief_path":brief_path}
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
    parser.add_argument("--fixture",type=Path,help="local Crossref-format envelope; never makes a network call")
    parser.add_argument("--cycles",type=int,choices=range(1,25),default=1,metavar="1..24")
    parser.add_argument("--interval",type=int,default=60,help="seconds between scan starts, 0..86400 (minimum 30 for live repeats)")
    parser.add_argument("--export-brief",metavar="RUN_ID",help="recover a committed Markdown brief without fetching papers")
    opts=parser.parse_args()
    if opts.export_brief is not None:
        if opts.fixture or opts.cycles!=1:
            parser.error("--export-brief cannot be combined with replay or repeat scans")
        try:
            path=export_brief(opts.workspace,opts.export_brief)
        except (ValueError,LookupError,sqlite3.Error,OSError) as error:
            print(f"Brief not exported: {error}",file=sys.stderr)
            return 1
        print(f"Saved brief: {path.name}")
        return 0
    if not 0<=opts.interval<=86400 or (opts.cycles>1 and not opts.fixture and opts.interval<30):
        parser.error("invalid interval (use at least 30 seconds for live repeats)")
    def stop(_sig,_frame):
        raise StopRun()
    signal.signal(signal.SIGINT,stop)
    signal.signal(signal.SIGTERM,stop)
    def printer(stage,fields):
        print(f"{stage.upper():<10} {json.dumps(fields, ensure_ascii=True)}",flush=True)
    def stop_check():
        if (opts.workspace/"STOP").exists():
            raise StopRun()
    def pause(remaining):
        while remaining>0:
            stop_check()
            before=time.monotonic()
            time.sleep(min(.25,remaining))
            remaining-=time.monotonic()-before
    print(f"PAPER INBOX  |  {now()}",flush=True)
    failures=0
    provider=fetch
    if opts.fixture:
        def provider(**kwargs):
            with opts.fixture.open("rb") as f:
                return decode_works(f.read(512*1024+1),kwargs["limit"])
    try:
        for n in range(1,opts.cycles+1):
            stop_check()
            start=time.monotonic()
            printer("cycle",{"cycle":n,"total":opts.cycles})
            try:
                summary=run(opts.workspace,opts.topic,opts.limit,provider=provider,printer=printer)
            except StopRun:
                raise
            except Exception as e:
                failures+=1
                print(f"Scan could not complete: {type(e).__name__}. See audit.jsonl.",file=sys.stderr,flush=True)
                if failures>=2:
                    return 1
            else:
                failures=0
                print("\nREADING QUEUE",flush=True)
                if not summary["new"]:
                    print("No new relevant records.",flush=True)
                for row in summary["new"]:
                    title=ascii(row["title"])[1:-1]
                    print(f"  {title}\n  {row['link']}",flush=True)
                if summary["brief_path"]:
                    print(f"Saved brief: {summary['brief_path'].name}",flush=True)
            if n<opts.cycles:
                rest=max(0,opts.interval-(time.monotonic()-start))
                printer("waiting",{"next_cycle":n+1,"seconds":round(rest,2)})
                pause(rest)
        return 1 if failures else 0
    except StopRun:
        print("Stopped by operator.",file=sys.stderr,flush=True)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
