import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gather_resources


class GatherResourcesTests(unittest.TestCase):
    def run_pipeline(self, urls, old_links, fetch, max_seconds=0):
        chapter = {"id": "sample", "title": "Sample", "covers": [{"references": urls}]}
        with tempfile.TemporaryDirectory() as tmp:
            previous = os.getcwd()
            os.chdir(tmp)
            try:
                Path("user.cfg").write_text('{"Languages": ["en_US"]}')
                Path("Resources-en_US").mkdir()
                Path("Resources-en_US/Links.json").write_text(json.dumps(old_links))
                with patch.object(sys, "argv", ["gather_resources.py", "0", "--max-seconds", str(max_seconds)]), \
                     patch.object(gather_resources, "chapter_metas_for_all_books", return_value=[chapter]), \
                     patch.object(gather_resources, "fetch_title_for_url", side_effect=fetch), \
                     contextlib.redirect_stdout(io.StringIO()):
                    gather_resources.main()
                return json.loads(Path("Resources-en_US/Links.json").read_text())
            finally:
                os.chdir(previous)

    def test_rate_limit_preserves_cache_and_defers_host(self):
        first = "https://example.test/one"
        second = "https://example.test/two"
        other = "https://other.test/three"
        calls = []

        def fetch(url):
            calls.append(url)
            if url == first:
                raise HTTPError(url, 429, "rate limited", {}, None)
            return "Fresh title"

        old = {first: {"title": "Cached title", "date": "2020-01-01T00:00"}}
        links = self.run_pipeline([first, second, other, other], old, fetch)
        self.assertEqual(calls, [first, other])
        self.assertEqual(links[first], old[first])
        self.assertEqual(links[second], {"title": second})
        self.assertEqual(links[other]["title"], "Fresh title")
        self.assertIn("date", links[other])

    def test_deadline_interrupts_fetch_and_retains_all_links(self):
        first = "https://example.test/one"
        second = "https://other.test/two"

        def fetch(_url):
            time.sleep(5)
            return "Too late"

        start = time.monotonic()
        links = self.run_pipeline([first, second], {}, fetch, max_seconds=1)
        self.assertLess(time.monotonic() - start, 4)
        self.assertEqual(links, {first: {"title": first}, second: {"title": second}})

    def test_failed_full_refresh_keeps_existing_entry(self):
        url = "https://example.test/one"
        old = {url: {"title": "Old title", "date": "2020-01-01T00:00"}}
        links = self.run_pipeline([url], old, lambda _: (_ for _ in ()).throw(OSError("unavailable")))
        self.assertEqual(links[url], old[url])


if __name__ == "__main__":
    unittest.main()
