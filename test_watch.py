import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

class Scheduler(unittest.TestCase):
    def test_two_offline_cycles_file_then_deduplicate(self):
        with tempfile.TemporaryDirectory() as temp:
            cmd=[sys.executable,"-B","paper_inbox.py","--fixture","demo-fixture.json",
                 "--workspace",temp,"--cycles","2","--interval","0"]
            p=subprocess.run(cmd,text=True,capture_output=True,timeout=8)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(len(list(Path(temp).glob("brief-*.md"))),1)
            self.assertIn('"cycle": 2',p.stdout)
            self.assertIn('"already_filed": 3',p.stdout)
    def test_stop_marker_blocks_start(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp)/"STOP").touch()
            p=subprocess.run([sys.executable,"-B","paper_inbox.py","--fixture","demo-fixture.json","--workspace",temp],
                             text=True,capture_output=True,timeout=8)
            self.assertEqual(p.returncode,2,p.stderr)
            self.assertFalse((Path(temp)/"inbox.sqlite3").exists())
