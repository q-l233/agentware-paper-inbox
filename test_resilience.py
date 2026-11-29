import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import paper_inbox as app

PROVIDER = lambda **_: [{"DOI":"10.2000/pending","title":["LLM agents for tool calling"]}]
QUIET = lambda *_: None

class Resilience(unittest.TestCase):
    def test_next_unattended_scan_recovers_brief_before_source_failure(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with patch.object(app,"publish_brief",side_effect=OSError("simulated storage outage")):
                first=app.run(root,provider=PROVIDER,printer=QUIET)
            self.assertIsNone(first["brief_path"])
            target=root/f"brief-{first['run']}.md"
            self.assertFalse(target.exists())
            def unavailable(**_):
                self.assertTrue(target.is_file(),"saved brief must be recovered before contacting source")
                raise TimeoutError("source temporarily unavailable")
            with self.assertRaises(TimeoutError):
                app.run(root,provider=unavailable,printer=QUIET)
            self.assertIn("https://doi.org/10.2000/pending",target.read_text())
            self.assertEqual(app.run(root,provider=PROVIDER,printer=QUIET)["filed"],0)
            events=[json.loads(t) for t in (root/"audit.jsonl").read_text().splitlines()]
            self.assertEqual([e["brief_run"] for e in events if e["stage"]=="brief_recovered"],[first["run"]])

    def test_stopped_scan_does_not_recover_or_refetch(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with patch.object(app,"publish_brief",side_effect=OSError):
                first=app.run(root,provider=PROVIDER,printer=QUIET)
            (root/"STOP").touch()
            with self.assertRaises(app.StopRun):
                app.run(root,provider=lambda **_: self.fail("fetch after stop"),printer=QUIET)
            self.assertFalse((root/f"brief-{first['run']}.md").exists())

    def test_crossref_search_applies_recency_before_limiting(self):
        from unittest.mock import MagicMock
        opener=MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value=b'{"message":{"items":[]}}'
        with patch.object(app.request,"build_opener",return_value=opener):
            self.assertEqual(app.fetch("agents",12),[])
        req=opener.open.call_args.args[0]
        url=urlsplit(req.full_url)
        query=parse_qs(url.query)
        self.assertEqual((url.scheme,url.netloc,url.path),("https","api.crossref.org","/works"))
        self.assertEqual(query["rows"],["12"])
        today=app.datetime.now(app.timezone.utc).date()
        since=today-app.timedelta(days=365)
        self.assertEqual(query["filter"],[f"from-pub-date:{since},until-pub-date:{today}"])

    def test_conflict_does_not_overwrite_or_block_new_intake(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with patch.object(app,"publish_brief",side_effect=OSError):
                first=app.run(root,provider=PROVIDER,printer=QUIET)
            conflict=root/f"brief-{first['run']}.md"
            conflict.write_text("user edit")
            second=app.run(root,provider=lambda **_:[{"DOI":"10.2000/new","title":["LLM agents for tool calling"]}],printer=QUIET)
            self.assertEqual(conflict.read_text(),"user edit")
            self.assertEqual(second["filed"],1)
            self.assertTrue(second["brief_path"].is_file())
            self.assertIn("brief_recovery_deferred",(root/"audit.jsonl").read_text())
            conflict.unlink()
            app.run(root,provider=PROVIDER,printer=QUIET)
            self.assertIn("10.2000/pending",conflict.read_text())

    def test_hard_process_exit_after_file_before_acknowledgement(self):
        import sqlite3
        import subprocess
        import sys
        from contextlib import closing
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            child='''import os, sys, paper_inbox as app
app.settle_brief=lambda *_: os._exit(71)
app.run(sys.argv[1],provider=lambda **_: [{"DOI":"10.2000/pending","title":["LLM agents for tool calling"]}],printer=lambda *_:None)
'''
            result=subprocess.run([sys.executable,"-c",child,str(root)],cwd=Path(__file__).resolve().parent,timeout=5)
            self.assertEqual(result.returncode,71)
            [target]=root.glob("brief-*.md")
            snapshot=target.read_bytes()
            with closing(sqlite3.connect(root/"inbox.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM pending_briefs").fetchone(),(1,))
            second=app.run(root,provider=PROVIDER,printer=QUIET)
            self.assertEqual(second["filed"],0)
            self.assertEqual(list(root.glob("brief-*.md")),[target])
            self.assertEqual(target.read_bytes(),snapshot)
            with closing(sqlite3.connect(root/"inbox.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM pending_briefs").fetchone(),(0,))

    def test_saturation_switches_one_live_scan_to_recent_window(self):
        from io import BytesIO
        from unittest.mock import Mock
        today=app.datetime.now(app.timezone.utc).date()
        def response(doi):
            return BytesIO(json.dumps({"message":{"items":[{
                "DOI":doi,"title":["LLM agents for tool calling"],
                "published":{"date-parts":[[today.year,today.month,today.day]]}
            }]}}).encode())
        opener=Mock()
        opener.open.side_effect=[response(k) for k in
            ("10.2000/first","10.2000/first","10.2000/recent","10.2000/first")]
        with tempfile.TemporaryDirectory() as d, patch.object(app.request,"build_opener",return_value=opener):
            filed=[app.run(d,printer=QUIET)["filed"] for _ in range(4)]
            self.assertEqual(filed,[1,0,1,0])
        days=[]
        for call in opener.open.call_args_list:
            url=call.args[0].full_url
            value=parse_qs(urlsplit(url).query)["filter"][0]
            since=value.split(",")[0].split(":")[1]
            days.append((today-app.datetime.fromisoformat(since).date()).days)
        self.assertEqual(days,[365,365,45,365])

    def test_repetitive_titles_schedule_discovery_without_discarding_any_dois(self):
        from io import BytesIO
        from unittest.mock import Mock
        today=app.datetime.now(app.timezone.utc).date()
        def record(i,title):
            return {"DOI":f"10.2000/{i}","title":[title],
                    "published":{"date-parts":[[today.year,today.month,today.day]]}}
        repeated=[record(i,"Retrieval-Augmented Generation") for i in range(8)]
        diverse=[record(i,"Retrieval-Augmented Generation chapter "+str(i)) for i in range(8,16)]
        def encode(items):
            return BytesIO(json.dumps({"message":{"items":items}}).encode())
        opener=Mock()
        opener.open.side_effect=[encode(repeated),encode(diverse),encode(diverse)]
        with tempfile.TemporaryDirectory() as d, patch.object(app.request,"build_opener",return_value=opener):
            self.assertEqual([app.run(d,topic="retrieval",printer=QUIET)["filed"] for _ in range(3)],[8,8,0])
        days=[]
        for call in opener.open.call_args_list:
            query=parse_qs(urlsplit(call.args[0].full_url).query)["filter"][0]
            since=query.split(",")[0].split(":")[1]
            days.append((today-app.datetime.fromisoformat(since).date()).days)
        self.assertEqual(days,[365,45,365])

    def test_exhausted_recent_scan_gets_one_bounded_page_then_resumes_wide(self):
        from io import BytesIO
        from unittest.mock import Mock
        from urllib.error import HTTPError
        today=app.datetime.now(app.timezone.utc).date()
        def response(doi):
            return BytesIO(json.dumps({"message":{"items":[{
                "DOI":doi,"title":["LLM agents for tool calling"],
                "published":{"date-parts":[[today.year,today.month,today.day]]}
            }]}}).encode())
        a="10.2000/first"
        opener=Mock()
        opener.open.side_effect=[
            response(a),response(a),response(a),
            HTTPError("https://api.crossref.org/works",403,"unavailable",{},None),
            response("10.2000/next-page"),response(a)]
        with tempfile.TemporaryDirectory() as d, patch.object(app.request,"build_opener",return_value=opener):
            self.assertEqual([app.run(d,printer=QUIET)["filed"] for _ in range(3)],[1,0,0])
            with self.assertRaises(HTTPError):
                app.run(d,printer=QUIET)
            self.assertEqual([app.run(d,printer=QUIET)["filed"] for _ in range(2)],[1,0])
            scans=[json.loads(line) for line in (Path(d)/"audit.jsonl").read_text().splitlines()]
        calls=[parse_qs(urlsplit(c.args[0].full_url).query) for c in opener.open.call_args_list]
        self.assertEqual([c.get("offset",["0"])[0] for c in calls],["0","0","0","12","12","0"])
        self.assertEqual([e["lookback_days"] for e in scans if e["stage"]=="fetch"],[365,365,45,365,365,365])
        self.assertEqual([e.get("page_offset",0) for e in scans if e["stage"]=="fetch"],[0,0,0,12,12,0])

    def test_existing_recent_lane_is_resumed(self):
        import sqlite3
        from contextlib import closing
        from io import BytesIO
        from unittest.mock import Mock
        today=app.datetime.now(app.timezone.utc).date()
        with tempfile.TemporaryDirectory() as d:
            with closing(sqlite3.connect(Path(d)/"inbox.sqlite3")) as db, db:
                db.execute("CREATE TABLE topic_queries (topic TEXT PRIMARY KEY, lookback INTEGER NOT NULL)")
                db.execute("INSERT INTO topic_queries VALUES ('agents',45)")
            opener=Mock()
            opener.open.return_value=BytesIO(b'{"message":{"items":[]}}')
            with patch.object(app.request,"build_opener",return_value=opener):
                self.assertEqual(app.run(d,printer=QUIET)["filed"],0)
            req=opener.open.call_args.args[0]
            self.assertEqual(parse_qs(urlsplit(req.full_url).query)["filter"],
                             [f"from-pub-date:{today-app.timedelta(days=45)},until-pub-date:{today}"])

    def test_fetch_cannot_traverse_arbitrary_offsets_or_offset_the_recent_lane(self):
        with patch.object(app.request,"build_opener") as connection:
            for days,offset in ((365,36),(45,12),(365,-1),(365,False)):
                with self.subTest(days=days,offset=offset), self.assertRaises(ValueError):
                    app.fetch("agents",12,lookback_days=days,page_offset=offset)
            connection.assert_not_called()

    def test_restart_with_changed_limit_does_not_use_old_page_boundary(self):
        from io import BytesIO
        from unittest.mock import Mock
        today=app.datetime.now(app.timezone.utc).date()
        candidates=[{"DOI":f"10.2000/record-{i}", "title":[f"LLM agents for tool calling {i}"],
                     "published":{"date-parts":[[today.year,today.month,today.day]]}}
                    for i in range(60)]
        for limit,expected in ((8,0),(12,12),(25,13)):
            with self.subTest(limit=limit), tempfile.TemporaryDirectory() as d:
                calls=[]
                def response(req,**_):
                    query=parse_qs(urlsplit(req.full_url).query)
                    offset=int(query.get("offset",["0"])[0])
                    rows=int(query["rows"][0])
                    calls.append((rows,offset))
                    return BytesIO(json.dumps({"message":{"items":candidates[offset:offset+rows]}}).encode())
                opener=Mock()
                opener.open.side_effect=response
                with patch.object(app.request,"build_opener",return_value=opener):
                    for _ in range(3):
                        app.run(d,limit=12,printer=QUIET)
                    report=app.run(d,limit=limit,printer=QUIET)
                self.assertEqual(calls[-1],(limit,12 if limit==12 else 0))
                self.assertEqual(report["filed"],expected)

    def test_legacy_second_page_without_a_size_restarts_at_first_page(self):
        import sqlite3
        from contextlib import closing
        from io import BytesIO
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as d:
            with closing(sqlite3.connect(Path(d)/"inbox.sqlite3")) as db, db:
                db.execute("CREATE TABLE topic_query_lanes (topic TEXT PRIMARY KEY, lane TEXT NOT NULL)")
                db.execute("INSERT INTO topic_query_lanes VALUES ('agents','second-wide-page')")
            opener=Mock()
            opener.open.return_value=BytesIO(b'{"message":{"items":[]}}')
            with patch.object(app.request,"build_opener",return_value=opener):
                app.run(d,printer=QUIET)
            self.assertNotIn("offset",parse_qs(urlsplit(opener.open.call_args.args[0].full_url).query))
