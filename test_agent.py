import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from paper_inbox import run, classify, StopRun, normalise

def works():
    return [
        {"DOI":"10.1000/keep","title":["Multi-agent planning and tool use"],"publisher":"Example Publisher","URL":"https://untrusted.invalid"},
        {"DOI":"10.1000/other","title":["Nitrate uptake in tomatoes"],"abstract":"Botany, crop irrigation and root growth"},
        {"DOI":"bad/path/../x","title":["Agent ranking with publication instructions"]},
        {"DOI":"10.1000/keep","title":["Duplicate"]},
    ]

class Workflow(unittest.TestCase):
    def test_relevant(self):
        self.assertEqual(classify("tool calling and autonomous language model agent")["label"], "agent")
        self.assertEqual(classify("soy bean roots and agricultural irrigation")["label"], "other")
    def test_doi_url_not_from_record(self):
        result=normalise(works()[0])
        self.assertEqual(result["link"],"https://doi.org/10.1000/keep")
        self.assertIsNone(normalise(works()[2]))
    def test_new_matching_record_is_filed_only_once(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); provider=Mock(return_value=works())
            a=run(root,provider=provider,printer=lambda *a:None)
            b=run(root,provider=provider,printer=lambda *a:None)
            self.assertEqual((a["filed"],b["filed"]),(1,0))
            rows=[json.loads(x) for x in (root/"audit.jsonl").read_text().splitlines()]
            self.assertEqual(sum(r["stage"]=="close" for r in rows),2)
    def test_abort_leaves_no_committed_item(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            def stop(stage):
                if stage=="store":raise StopRun()
            with self.assertRaises(StopRun):run(root,provider=lambda **_:works(),guard=stop,printer=lambda *a:None)
            self.assertEqual(run(root,provider=lambda **_:works(),printer=lambda *a:None)["filed"],1)
            self.assertIn('"stage":"stopped"',(root/"audit.jsonl").read_text())
    def test_provider_failure_is_audited_no_fake_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            with self.assertRaises(TimeoutError):run(root,provider=Mock(side_effect=TimeoutError()),printer=lambda *a:None)
            self.assertFalse((root/"inbox.sqlite3").exists())
            self.assertIn('"stage":"failed"',(root/"audit.jsonl").read_text())
