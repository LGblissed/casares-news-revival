"""Exercise the edition CLI and actual HTTP I/O with synthetic local publishers."""

from datetime import datetime, timezone
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
from threading import Thread
from unittest import TestCase, mock
from urllib.parse import urlsplit
from urllib.request import urlopen
from uuid import uuid4

import edition

FIXTURES = Path(__file__).parent / "fixtures"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


class PipelineTest(TestCase):
    def test_publish_and_recover_across_real_http_requests(self):
        workspace = edition.ROOT / ".cache" / f"pipeline-{uuid4().hex}"
        self.assertTrue(workspace.resolve().is_relative_to(edition.ROOT.resolve()))
        workspace.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, workspace)
        settings = workspace / "fixture"
        (settings / "data").mkdir(parents=True)
        shutil.copytree(edition.ROOT / "site", settings / "site")
        sources = [
            {"id": key, "name": key, "url": f"https://{host}/", "feed": f"https://{host}/feed/",
             "trailingSlash": True, "acceptance": "ACTIVE", "reuseEvidence": "fixture"}
            for key, host in [("one", "example.test"), ("two", "second.test")]
        ]
        sources.append({"id": "link", "name": "Enlace", "url": "https://link.test/",
                        "feed": "https://link.test/feed/", "acceptance": "LINK_ONLY"})
        edition.write_json(settings / "data" / "sources.json", sources)
        edition.write_json(settings / "data" / "seed.json", {
            "date": "2026-12-03",
            "articles": [{"source": "link", "title": "Referencia editorial", "url": "https://link.test/publicada",
                          "published": "2026-12-01", "category": "Cultura"}],
        })
        bodies = {
            "example.test": (FIXTURES / "feed.xml").read_bytes(),
            "second.test": (FIXTURES / "atom.xml").read_bytes(),
        }
        statuses = dict.fromkeys(bodies, 200)
        conditionals = []

        class Publisher(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                _, host, path = self.path.split("/", 2)
                if path == "robots.txt":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"User-agent: *\nAllow: /feed/\n")
                    return
                status = statuses[host]
                conditionals.append((host, self.headers.get("If-None-Match")))
                self.send_response(status)
                self.send_header("ETag", '"fixture-v1"')
                self.end_headers()
                if status == 200:
                    self.wfile.write(bodies[host])

        def serve(handler):
            remote = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            thread = Thread(target=remote.serve_forever, daemon=True)
            thread.start()

            def stop():
                remote.shutdown()
                remote.server_close()
                thread.join()

            self.addCleanup(stop)
            return f"http://127.0.0.1:{remote.server_port}"

        endpoint = serve(Publisher)
        output = workspace / "dist"
        state = workspace / "edition.json"

        def request(url, **kwargs):
            parsed = urlsplit(url)
            self.assertIn(parsed.hostname, bodies)
            return edition.fetch(f"{endpoint}/{parsed.hostname}{parsed.path}", **kwargs)

        original_collect = edition.collect

        def collect_local(sources, state, now):
            fixed = datetime(2026, 12, 3, 15, tzinfo=timezone.utc)
            return original_collect(sources, state, fixed, request)

        def refresh():
            args = ["edition.py", "refresh", "--out", str(output), "--state", str(state)]
            with mock.patch("sys.argv", args), mock.patch.object(edition, "ROOT", settings), \
                    mock.patch.object(edition, "collect", collect_local):
                return edition.main()

        self.assertEqual(refresh(), 0)
        self.assertTrue(state.is_file())
        public = serve(partial(QuietHandler, directory=output))

        def read_edition():
            with urlopen(f"{public}/news.json", timeout=3) as response:
                return json.load(response)

        first = read_edition()
        self.assertEqual([item["title"] for item in first["articles"]],
                         ["Árboles & cultura", "Biblioteca abierta", "Referencia editorial"])
        self.assertEqual(first["articles"][-1]["url"], first["articles"][-1]["via"])
        self.assertEqual(first["articles"][0]["published"], "2026-12-03T02:45:00Z")
        with urlopen(f"{public}/index.html", timeout=3) as response:
            self.assertIn(b"assets/app.mjs", response.read())
        statuses.update({"example.test": 304, "second.test": 410})
        self.assertEqual(refresh(), 0)
        partial_edition = read_edition()
        self.assertEqual(partial_edition["articles"], first["articles"])
        self.assertEqual([source["status"] for source in partial_edition["sources"]], ["unchanged", "blocked", "seed"])
        self.assertIn(("example.test", '"fixture-v1"'), conditionals)
        statuses["example.test"] = 410
        self.assertEqual(refresh(), 1)
        self.assertEqual(read_edition()["articles"], first["articles"])
        statuses["second.test"] = 200
        self.assertEqual(refresh(), 0)
        self.assertEqual([source["status"] for source in read_edition()["sources"]], ["blocked", "unchanged", "seed"])
