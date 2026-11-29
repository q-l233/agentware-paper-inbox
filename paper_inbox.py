"""Run one autonomous, bounded research-inbox scan."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager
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
import unicodedata
import urllib.parse as parse
import urllib.request as request
from uuid import uuid4

TOPICS = {"agents":"language model agents", "retrieval":"retrieval augmented generation"}
FETCH_BUDGET_S = 13
STOP_POLL_S = .25
DOI = re.compile(r"10\.\d{4,9}/[-._;()/:a-z0-9+%]+", re.I)
WORDS = re.compile(r"[a-z][a-z0-9]{1,}")
SIGNALS = {
    "agents": re.compile(r"\b(?:llm|large language model|language model|generative ai|foundation model)s?\b.{0,70}\b(?:agent|agentic|tool use|tool call\w*)s?\b|\b(?:agent|agentic|tool use|tool call\w*)s?\b.{0,70}\b(?:llm|large language model|language model|foundation model)s?\b|\b(?:multi agent|autonomous agent|agentic workflow|tool using agent|agent benchmark)\w*"),
    "retrieval": re.compile(r"\b(?:retrieval augmented|retrieval grounding|retrieval for language model|grounded generation|rag (?:pipeline|system|evaluation)|(?:retrieval|retriever|rerank\w*)[^.]{0,65}(?:language model|llm|grounded answer|generation))\b"),
}
# Separate semantic cue families let a benchmark omitting "agent" still
# qualify, without treating any mention of a tool or of RAG as sufficient.
MODEL_CUE = re.compile(r"\b(?:llms?|large language models?|language models?|generative ai|foundation models?|ai agents?|model context protocol)\b")
ACTION_CUE = re.compile(r"\b(?:tool (?:use|using|call\w*|invocation|retrieval|augmented)|function call\w*|api (?:call\w*|bench\w*)|(?:agent\w*|tool) (?:architecture|planning|workflow|orchestration)\w*)\b")
ACTION_SPECIAL = re.compile(r"\b(?:tool (?:use|call\w*|invocation)|function call\w*|agent architectures?)\b")
RESEARCH_CUE = re.compile(r"\b(?:benchmark\w*|testing|evaluat\w*|workflow\w*|orchestrat\w*)\b")
OTHER_DOMAIN = re.compile(r"\b(?:machin\w*|cutting tools?|embedded (?:systems?|operating)|microcontroller\w*|power grids?|energy routing|robotic manipulation|industrial tooling)\b")
RAG_CONTEXT = re.compile(r"\b(?:llms?|multilingual|generat\w*|factual|chunk\w*|embedding\w*|retrieval|rerank\w*|citation\w*|prompt\w*|inference)\b")
RAG_STATUS = re.compile(r"\b(?:red amber green|rag status|status dashboard)\b")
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
    signal=bool(SIGNALS[topic].search(clean_text)) if topic is not None else False
    cue=None
    if topic=="agents":
        has_model=bool(MODEL_CUE.search(clean_text))
        if not has_model and OTHER_DOMAIN.search(clean_text):
            signal=False
        elif ACTION_CUE.search(clean_text) and (has_model or
                (ACTION_SPECIAL.search(clean_text) and RESEARCH_CUE.search(clean_text))):
            cue="tool-use context"
    elif topic=="retrieval":
        if RAG_STATUS.search(clean_text):
            signal=False
        elif re.search(r"\bRAG\b",text) and RAG_CONTEXT.search(clean_text):
            cue="retrieval-specific RAG context"
    match=bool((signal and score>=0) or cue) if topic is not None else bool(score>=1 and why)
    evidence=([cue] if cue else [])+[w for _,w in sorted(why,reverse=True)]
    return {"label":"agent" if match else "other","margin":round(score+(2 if signal or cue else 0),3),
            "evidence":evidence[:4],"topic_match":bool(signal or cue)}

def publication_parts(item):
    pub=item.get("published") if isinstance(item,dict) else None
    rows=pub.get("date-parts") if isinstance(pub,dict) else None
    parts=rows[0] if isinstance(rows,list) and rows else None
    if not isinstance(parts,list) or not 1<=len(parts)<=3 or any(type(v) is not int for v in parts):
        return None
    try:
        date=datetime(*(parts+[1,1])[:3],tzinfo=timezone.utc).date()
    except (ValueError,TypeError,OverflowError):
        return None
    return date,len(parts)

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
    record={"doi":doi,"title":title,"publisher":clean(item.get("publisher"),100),
            "link":"https://doi.org/"+parse.quote(doi,safe="/-._;():+"),**classification}
    published=publication_parts(item)
    if published:
        date,precision=published
        record["publication_date"]=date.isoformat()[:(4,7,10)[precision-1]]
    kind=item.get("type")
    if isinstance(kind,str) and len(kind)<=40 and re.fullmatch(r"[a-z]+(?:-[a-z]+)*",kind):
        record["work_type"]=kind.replace("-"," ")
    return record

def decode_works(raw,limit,today=None,lookback_days=365):
    if len(raw)>512*1024:
        raise ValueError("source response exceeds byte budget")
    envelope=json.loads(raw)
    container=envelope.get("message") if isinstance(envelope,dict) else None
    items=container.get("items") if isinstance(container,dict) else None
    if not isinstance(items,list) or len(items)>limit:
        raise ValueError("invalid or oversize works list")
    today=today or datetime.now(timezone.utc).date()
    since=today-timedelta(days=lookback_days)
    bounded=[]
    for item in items:
        published=publication_parts(item)
        if published and since<=published[0]<=today:
            bounded.append(item)
    return bounded

@contextmanager
def watch_request(deadline, guard, enabled):
    # The first-party CLI owns its main thread. Do not claim ownership of
    # another timer or change signal handling for embedded callers.
    if not enabled or not hasattr(signal,"setitimer") or signal.getitimer(signal.ITIMER_REAL)!=(0,0):
        yield
        return
    def tick(_sig,_frame):
        guard("fetch_wait")
        if time.monotonic()>=deadline:
            raise TimeoutError("request exceeded the fetch budget")
    old=signal.signal(signal.SIGALRM,tick)
    try:
        signal.setitimer(signal.ITIMER_REAL,max(.001,min(STOP_POLL_S,deadline-time.monotonic())),STOP_POLL_S)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,old)

def fetch(topic,limit,notify=lambda *_a,**_k:None,guard=lambda _:None,lookback_days=365,page_offset=0,
          watch_wait=False):
    # The reply cannot change the fixed host or path.
    today=datetime.now(timezone.utc).date()
    if lookback_days not in (45,365):
        raise ValueError("unexpected query window")
    if (type(page_offset) is not int or page_offset not in (0,limit)
            or not 1<=limit<=25 or (page_offset and lookback_days!=365)):
        raise ValueError("unexpected page offset or limit")
    since=today-timedelta(days=lookback_days)
    params={"query.title":TOPICS[topic],"rows":limit,
            "filter":f"from-pub-date:{since},until-pub-date:{today}"}
    if page_offset:
        params["offset"]=page_offset
    q=parse.urlencode(params)
    req=request.Request("https://api.crossref.org/works?"+q,
                        headers={"User-Agent":"PaperInbox/1.1","Accept":"application/json"})
    opener=request.build_opener(NoRedirect)
    deadline=time.monotonic()+FETCH_BUDGET_S
    for attempt in range(1,3):
        guard("fetch")
        remaining=deadline-time.monotonic()
        if remaining<=0:
            raise TimeoutError("request exceeded the fetch budget")
        try:
            with watch_request(deadline,guard,watch_wait):
                with opener.open(req,timeout=min(6,remaining)) as response:
                    raw=response.read(512*1024+1)
            guard("fetch")
            if time.monotonic()>=deadline:
                raise TimeoutError("request exceeded the fetch budget")
            return decode_works(raw,limit,today,lookback_days)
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

def title_key(title):
    text=unicodedata.normalize("NFKC",title).casefold()
    return " ".join("".join(" " if unicodedata.category(c)=="Pd" else c for c in text).split())

def markdown_for(topic,filed):
    lines=["# Paper Inbox reading brief","",f"Topic: {topic}",""]
    groups={}
    for i,row in enumerate(filed):
        groups.setdefault(title_key(row["title"]) or i,[]).append(row)
    for group in groups.values():
        row=group[0]
        caption=re.sub(r"([\\`*_[\]<>])",r"\\\1",row["title"])
        lines.append(f"- {caption}")
        if len(group)>1:
            lines.append(f"  - Same title, separate DOIs ({len(group)}); they have not been merged.")
        for row in group:
            lines.append(f"  - DOI: {row['link']}")
            if row.get("publication_date"):
                lines.append(f"    - Published: {row['publication_date']}")
            if row.get("work_type"):
                lines.append(f"    - Type: {row['work_type']}")
            lines.append(f"    - Match evidence: {', '.join(row['evidence']) or 'topic phrase'}")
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

def settle_brief(db, ident, delivered):
    with db:
        if delivered:
            db.execute("DELETE FROM pending_briefs WHERE run_id=?",(ident,))
        else:
            db.execute("UPDATE pending_briefs SET attempts=attempts+1 WHERE run_id=?",(ident,))

def recover_pending(root, notify, check):
    """Drain up to eight committed briefs, without a request to the source."""
    path=root/"inbox.sqlite3"
    if not path.exists():
        return
    with closing(sqlite3.connect(path,timeout=3)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pending_briefs'").fetchone():
            return  # Compatible with workspaces created before the outbox.
        pending=db.execute(
            "SELECT pending_briefs.run_id, briefs.body FROM pending_briefs "
            "JOIN briefs USING(run_id) ORDER BY attempts, pending_briefs.rowid LIMIT 8"
        ).fetchall()
        for ident,body in pending:
            check("recover_brief")
            if not re.fullmatch(r"[0-9a-f]{12}",ident):
                settle_brief(db,ident,False)
                notify("brief_recovery_deferred",error="invalid_run_id")
                continue
            try:
                target=publish_brief(root,ident,body,guard=check)
            except OSError as error:
                settle_brief(db,ident,False)
                notify("brief_recovery_deferred",brief_run=ident,error=type(error).__name__)
            else:
                settle_brief(db,ident,True)
                notify("brief_recovered",brief_run=ident,file=target.name)

QUERY_LANES={"wide":(365,0),"recent":(45,0),"second-wide-page":(365,1)}

def next_query_lane(root, topic, limit):
    db_path=root/"inbox.sqlite3"
    if not db_path.exists():
        return "wide"
    uri=db_path.absolute().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True,timeout=3)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='topic_query_schedule'").fetchone():
            row=db.execute("SELECT lane, page_size FROM topic_query_schedule WHERE topic=?",(topic,)).fetchone()
            if row:
                lane,saved_limit=row
                return lane if lane in QUERY_LANES and saved_limit==limit else "wide"
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='topic_query_lanes'").fetchone():
            row=db.execute("SELECT lane FROM topic_query_lanes WHERE topic=?",(topic,)).fetchone()
            if row:
                # Legacy rows have no recorded page size.
                return "recent" if row[0]=="recent" else "wide"
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='topic_queries'").fetchone():
            row=db.execute("SELECT lookback FROM topic_queries WHERE topic=?",(topic,)).fetchone()
            if row and row[0]==45:
                return "recent"
    return "wide"

def run(root,topic="agents",limit=12,provider=fetch,printer=print,guard=lambda _:None,watch_wait=False):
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
        recover_pending(root,event,check)
        check("fetch")
        live=provider is fetch
        lane=next_query_lane(root,topic,limit) if live else "wide"
        lookback,page=QUERY_LANES[lane]
        offset=page*limit
        event("fetch",source="Crossref Works API" if live else "local replay fixture",
              query=TOPICS[topic],lookback_days=lookback,page_offset=offset)
        rows=fetch(topic,limit,notify=event,guard=check,lookback_days=lookback,
                   page_offset=offset,watch_wait=watch_wait) if live else provider(topic=topic,limit=limit)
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
                    db.execute("CREATE TABLE IF NOT EXISTS pending_briefs "
                               "(run_id TEXT PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0)")
                    db.execute("INSERT INTO pending_briefs(run_id) VALUES (?)",(ident,))
                # Relevance can repeat the same first page indefinitely.
                # A successful exhausted wide scan switches to recent. If
                # that is also exhausted, look at one bounded second page.
                # Each stage still makes one query per scan (plus retry).
                if live:
                    # Even new DOIs may fill the first page with a few
                    # generic titles. Treat this as a discovery signal,
                    # never as proof that different works are duplicates.
                    unique_titles=len({title_key(x["title"]) or x["doi"] for x in ranked})
                    concentrated=len(ranked)>=6 and 3*unique_titles<=2*len(ranked)
                    upcoming="wide"
                    if lane=="wide" and ranked and (not filed or concentrated):
                        upcoming="recent"
                    elif lane=="recent" and not filed:
                        upcoming="second-wide-page"
                    db.execute("CREATE TABLE IF NOT EXISTS topic_query_schedule "
                               "(topic TEXT PRIMARY KEY, lane TEXT NOT NULL, page_size INTEGER NOT NULL)")
                    db.execute("INSERT OR REPLACE INTO topic_query_schedule VALUES (?,?,?)",(topic,upcoming,limit))
                check("store")
        finally:
            db.close()
        if cached_brief:
            try:
                brief_path=publish_brief(root,ident,cached_brief,guard=check)
                with closing(sqlite3.connect(root/"inbox.sqlite3",timeout=3)) as db:
                    settle_brief(db,ident,True)
                event("brief",file=brief_path.name)
            except (OSError,sqlite3.OperationalError) as e:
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
                summary=run(opts.workspace,opts.topic,opts.limit,provider=provider,printer=printer,watch_wait=not opts.fixture)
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
