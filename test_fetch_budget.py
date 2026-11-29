import json
import signal
from tempfile import TemporaryDirectory
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import paper_inbox as app


class FetchBudget(unittest.TestCase):
    @unittest.skipUnless(hasattr(signal,"setitimer"),"POSIX timer required for blocked-read cancellation")
    def test_live_command_rejects_late_valid_response_and_leaves_timer_clean(self):
        today=app.datetime.now(app.timezone.utc).date()
        class ValidResponse:
            def __enter__(self):
                return self
            def __exit__(self,*_):
                return False
            def read(self,_limit):
                time.sleep(1.2)  # Simulated service latency, no network.
                return json.dumps({"message":{"items":[{
                    "DOI":"10.1000/slow", "title":["LLM agents in tool calling"],
                    "published":{"date-parts":[[today.year,today.month,today.day]]}
                }]}}).encode()
        opener=Mock()
        opener.open.return_value=ValidResponse()
        original=signal.getsignal(signal.SIGALRM)
        cli_signals={key:signal.getsignal(key) for key in (signal.SIGINT,signal.SIGTERM)}
        start=time.monotonic()
        try:
            with TemporaryDirectory() as d, patch("sys.argv",["paper_inbox.py","--workspace",d]), \
                 patch.object(app,"FETCH_BUDGET_S",.4), \
                 patch.object(app.request,"build_opener",return_value=opener), \
                 patch("builtins.print"):
                code=app.main()
                self.assertEqual(code,1)
                self.assertEqual(opener.open.call_count,1)
                self.assertFalse((Path(d)/"inbox.sqlite3").exists())
        finally:
            for key,handler in cli_signals.items():
                signal.signal(key,handler)
        self.assertLess(time.monotonic()-start,1.0)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL),(0.0,0.0))
        self.assertEqual(signal.getsignal(signal.SIGALRM),original)
