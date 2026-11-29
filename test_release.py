import contextlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import paper_inbox as app

PROVIDER = lambda **_: [{"DOI": "10.1000/recovery", "title": ["Benchmarking LLM multi-agent collaboration"]}]
QUIET = lambda *_: None
SOURCE = Path(__file__).resolve().parent

class ReleaseProof(unittest.TestCase):
    def test_partial_write_can_be_recovered_without_duplicate_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original_open, original_fdopen = Path.open, os.fdopen
            @contextlib.contextmanager
            def break_after_prefix(f):
                class PartialWriter:
                    def write(self, value):
                        f.write(value[:16])
                        f.flush()
                        raise OSError("simulated disk interruption")
                with f:
                    yield PartialWriter()
            def intercept_path(p, mode="r", *args, **kwargs):
                f = original_open(p, mode, *args, **kwargs)
                return break_after_prefix(f) if p.name.startswith("brief-") and mode in ("x","xb") else f
            def intercept_fd(fd, mode="r", *args, **kwargs):
                f = original_fdopen(fd, mode, *args, **kwargs)
                return break_after_prefix(f) if mode == "wb" else f
            with patch.object(Path, "open", intercept_path), patch.object(os, "fdopen", intercept_fd):
                summary = app.run(root, provider=PROVIDER, printer=QUIET)
            events = [json.loads(x) for x in (root/"audit.jsonl").read_text().splitlines()]
            self.assertIn("brief_export_failed", [e["stage"] for e in events])
            self.assertEqual(list(root.glob("brief-*.md")), [], "no incomplete file can become visible")
            self.assertEqual(list(root.glob(".brief-*.tmp")), [])
            with contextlib.closing(sqlite3.connect(root/"inbox.sqlite3")) as db:
                body, = db.execute("SELECT body FROM briefs WHERE run_id=?", (summary["run"],)).fetchone()
                self.assertEqual(db.execute("SELECT count(*) FROM papers").fetchone(), (1,))
            self.assertEqual(app.run(root, provider=PROVIDER, printer=QUIET)["filed"], 0)
            target = app.export_brief(root, summary["run"])
            self.assertEqual(target.read_bytes(), body.encode())
            self.assertEqual(app.export_brief(root, summary["run"]), target)
            self.assertEqual(list(root.glob("brief-*.md")), [target])

    def test_export_never_overwrites_an_existing_different_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            outcome = app.run(root, provider=PROVIDER, printer=QUIET)
            target = outcome["brief_path"]
            target.write_bytes(b"operator edit")
            with self.assertRaises(FileExistsError):
                app.export_brief(root, outcome["run"])
            self.assertEqual(target.read_bytes(), b"operator edit")

    def test_cli_recovers_exact_body_without_network_or_a_second_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            outcome=app.run(root,provider=PROVIDER,printer=QUIET)
            brief=outcome["brief_path"]
            data=brief.read_bytes()
            audit=(root/"audit.jsonl").read_bytes()
            brief.unlink()
            child=subprocess.run([sys.executable, str(SOURCE/"paper_inbox.py"), "--workspace", str(root),
                                  "--export-brief", outcome["run"]],capture_output=True,timeout=5)
            self.assertEqual(child.returncode,0,child.stderr)
            self.assertEqual(brief.read_bytes(),data)
            self.assertEqual((root/"audit.jsonl").read_bytes(),audit)

    def test_stop_between_staging_and_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def stop_on_publish(stage):
                if stage == "publish_brief":
                    raise app.StopRun()
            with self.assertRaises(app.StopRun):
                app.run(root,provider=PROVIDER,printer=QUIET,guard=stop_on_publish)
            self.assertEqual(list(root.glob("brief-*.md")),[])
            self.assertEqual(list(root.glob(".brief-*.tmp")),[])
            with contextlib.closing(sqlite3.connect(root/"inbox.sqlite3")) as db:
                ident,body=db.execute("SELECT run_id,body FROM briefs").fetchone()
            self.assertEqual(app.export_brief(root,ident).read_bytes(),body.encode())

    def test_sigterm_cancels_an_in_flight_http_request(self):
        self._verify_in_flight_stop(use_marker=False)

    @unittest.skipUnless(hasattr(signal,"setitimer"),"POSIX timer required for in-flight marker stop")
    def test_stop_file_cancels_an_in_flight_http_request_on_posix(self):
        self._verify_in_flight_stop(use_marker=True)

    def _verify_in_flight_stop(self,use_marker):
        received, release = threading.Event(), threading.Event()
        calls=[]
        class Slow(BaseHTTPRequestHandler):
            def do_GET(self):
                calls.append(self.path)
                received.set()
                release.wait(timeout=8)
            def log_message(self, *_):
                pass
        with ThreadingHTTPServer(("127.0.0.1", 0), Slow) as server, tempfile.TemporaryDirectory() as tmp:
            thread=threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            root=Path(tmp)
            child=r'''import paper_inbox as p
import sys
from urllib import request
workspace,url=sys.argv[1:]
normal_request=request.Request
normal_opener=request.build_opener
def local_request(official_url,**kwargs):
    assert official_url.startswith("https://api.crossref.org/works?")
    return normal_request(url,**kwargs)
request.Request=local_request
request.build_opener=lambda *x:normal_opener(request.ProxyHandler({}),*x)
sys.argv=["paper_inbox.py","--workspace",workspace]
raise SystemExit(p.main())
'''
            proc=subprocess.Popen([sys.executable,"-c",child,str(root),f"http://127.0.0.1:{server.server_port}/works"],cwd=SOURCE,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            try:
                self.assertTrue(received.wait(5), "server must receive the request before stop")
                start=time.monotonic()
                if use_marker:
                    (root/"STOP").touch()
                else:
                    proc.send_signal(signal.SIGTERM)
                out,err=proc.communicate(timeout=2)
                elapsed=time.monotonic()-start
                self.assertEqual(proc.returncode,2,(out,err))
                self.assertLess(elapsed,1.5)
                self.assertEqual(calls,["/works"])
                events=[json.loads(x) for x in (root/"audit.jsonl").read_text().splitlines()]
                self.assertEqual([e["stage"] for e in events], ["open","fetch","stopped"])
                self.assertFalse((root/"inbox.sqlite3").exists())
                self.assertEqual(list(root.glob("brief-*.md")),[])
                if os.environ.get("PAPER_INBOX_MEASURE_STOP")=="1":
                    print(f"HTTP request received; {'STOP file' if use_marker else 'SIGTERM'} to confirmed stop: {elapsed*1000:.1f} ms")
                    print(out, end="")
                    print(err, end="")
            finally:
                release.set()
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
                server.shutdown()
                thread.join()
