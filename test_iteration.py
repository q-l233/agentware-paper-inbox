import json
import tempfile
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from paper_inbox import classify, decode_works, fetch, run

class ImprovedWorkflow(unittest.TestCase):
    def test_topics_are_not_the_same(self):
        self.assertEqual(classify("Benchmarking LLM multi-agent collaboration", "agents")["label"],"agent")
        self.assertEqual(classify("Retrieval-augmented generation with query rewriting", "agents")["label"],"other")
        self.assertEqual(classify("Retrieval-augmented generation with query rewriting", "retrieval")["label"],"agent")
        self.assertEqual(classify("A procedural language for field agent models", "agents")["label"],"other")
    def test_bad_row_does_not_discard_neighbours(self):
        data={"message":{"items":[{"published":"malformed"},{"DOI":"10.1000/demo","published":{"date-parts":[[2026,11,1]]}}]}}
        self.assertEqual([v["DOI"] for v in decode_works(json.dumps(data).encode(),4,date(2026,11,2))],["10.1000/demo"])
    def test_rate_limited_retry_and_recovery(self):
        good=BytesIO(b'{"message":{"items":[]}}')
        h=HTTPError("https://api.crossref.org/works",429,"Rate limited",{"Retry-After":"0"},None)
        op=Mock(); op.open.side_effect=[h,good]; events=[]
        with patch("paper_inbox.request.build_opener",return_value=op):
            self.assertEqual(fetch("agents",4,notify=lambda stage,**data:events.append(stage)),[])
        self.assertEqual(op.open.call_count,2)
        self.assertIn("retry",events)
    def test_terminal_error_is_not_retried(self):
        h=HTTPError("https://api.crossref.org/works",403,"Forbidden",{},None)
        op=Mock();op.open.side_effect=h
        with patch("paper_inbox.request.build_opener",return_value=op),self.assertRaises(HTTPError):
            fetch("agents",4)
        self.assertEqual(op.open.call_count,1)
    def test_saved_brief_and_no_duplicate_on_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            provider=lambda **_: [{"DOI":"10.1000/demo","title":["Benchmarking LLM multi-agent collaboration"]}]
            a=run(root,provider=provider,printer=lambda *a:None)
            b=run(root,provider=provider,printer=lambda *a:None)
            self.assertEqual(a["filed"],1)
            self.assertEqual(b["filed"],0)
            self.assertTrue(a["brief_path"].is_file())
            self.assertIn("https://doi.org/10.1000/demo",a["brief_path"].read_text())
            self.assertIsNone(b["brief_path"])
