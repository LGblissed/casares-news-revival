from datetime import datetime, timedelta, timezone
from collections import Counter
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import random
import subprocess
import sys
from threading import Event, Thread
import unittest
from uuid import uuid4
from unittest.mock import Mock, patch
from urllib.error import URLError
from urllib.request import HTTPSHandler, ProxyHandler, build_opener
from urllib.response import addinfourl

import edition
from scripts import production
from scripts.acquisition_pacing import CLOCK_MARGIN, MAX_HOLD, PublisherPacing, pacing_policy


NOW = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
BASE = {"id": "fixture", "url": "https://fixture.test/", "feed": "https://fixture.test/feed/", "minutes": 30}


class Clock:
    def __init__(self, now=NOW):
        self.wall, self.elapsed = now, 0

    def advance(self, seconds):
        self.wall += timedelta(seconds=seconds)
        self.elapsed += seconds

    def now(self):
        return self.wall

    def timer(self):
        return self.elapsed


class PublisherPacingTests(unittest.TestCase):
    def gate(self, clock, store, request, *, sources=(BASE,), collectors=None, ledger=None):
        return PublisherPacing(sources, collectors or {}, {} if ledger is None else ledger,
                               store, clock=clock.now, timer=clock.timer, request=request)

    def test_clock_and_parser_apply_maximum_matching_rule_in_seconds(self):
        body = b"User-agent: other\nCrawl-delay: 9999\nUser-agent: *\nCrawl-delay: 3600\nUser-agent: CasaresNews\nCrawl-delay: 4.2\n"
        self.assertEqual(pacing_policy(body), (3600, None))
        self.assertEqual(pacing_policy(b"User-agent: casaresnews\nCrawl-delay: 0.0000001 # wait\n"), (1, None))
        with self.assertRaises(ValueError):
            pacing_policy(b"User-agent: *\nCrawl-delay: unclear\n")
        self.assertEqual(pacing_policy(b"User-agent: other\nCrawl-delay: unclear\n"), (0, None))
        self.assertFalse(edition.robots_allows(b"User-agent: *\nCrawl-delay: 1\nUser-agent: other\nDisallow: /",
                                             BASE["feed"]))

    def test_municipal_robots_uses_strict_rate_and_window_on_existing_checkpoints(self):
        rules = ("User-agent: *\nCrawl-delay: 60 # seconds\nVisit-time: 0300-1200\n"
                 "Request-rate: 6/60m\nRequest-rate: 3/60m 1200-0300\n")
        source = {**BASE, "id": "municipalidad", "url": "https://casares.gob.ar/",
                  "feed": "https://casares.gob.ar/feed/"}
        kwargs = dict(sources=[source], collectors={"municipalidad": {"robotsRules": rules}})
        self.assertEqual(pacing_policy(rules.encode()), (1200, (180, 720)))
        contacted = NOW.replace(hour=4, minute=23)
        ledger = {"casares.gob.ar": {"reserved": False, "at": contacted.isoformat(),
                                    "until": (contacted + timedelta(minutes=3)).isoformat(), "delaySeconds": 60}}
        wire, save = Mock(return_value=(200, {}, b"fixture")), Mock()
        restart = self.gate(Clock(contacted + timedelta(minutes=10)), save, wire, ledger=ledger, **kwargs)
        with self.assertRaises(edition.PublisherDeferred) as early:
            restart.send(source["feed"])
        self.assertEqual(early.exception.due, (contacted + timedelta(minutes=22)).isoformat())
        outside = self.gate(Clock(NOW), save, wire, **kwargs)
        with self.assertRaises(edition.PublisherDeferred) as overnight:
            outside.send(source["feed"])
        self.assertEqual(overnight.exception.due, (NOW + timedelta(days=1)).replace(hour=3, minute=2).isoformat())
        wire.assert_not_called()
        save.assert_not_called()
        self.gate(Clock(contacted + timedelta(minutes=22)), save, wire, ledger=ledger, **kwargs).send(source["feed"])
        wire.assert_called_once()

    def test_visit_window_closing_during_reservation_prevents_the_unsent_request(self):
        source = {**BASE, "id": "municipalidad", "url": "https://casares.gob.ar/",
                  "feed": "https://casares.gob.ar/feed/"}
        clock = Clock(NOW.replace(hour=11, minute=57, second=55))
        wire = Mock()
        gate = self.gate(clock, lambda _: clock.advance(10), wire, sources=[source])
        with self.assertRaises(edition.PublisherDeferred):
            gate.send(source["feed"])
        wire.assert_not_called()
        self.assertFalse(gate.finish()["casares.gob.ar"]["reserved"])

    def test_reservation_is_durable_before_first_request_and_shared_within_cycle(self):
        clock, order, persisted = Clock(), [], {}

        def save(state):
            order.append("durable")
            persisted.update(state)

        def wire(url, *, single_request):
            self.assertTrue(single_request)
            self.assertTrue(persisted["fixture.test"]["reserved"])
            order.append(url)
            return 200, {}, b""

        pacing = self.gate(clock, save, wire)
        pacing.send(BASE["feed"])
        pacing.send("https://fixture.test/details")
        self.assertEqual(order, ["durable", BASE["feed"], "https://fixture.test/details"])
        self.assertFalse(pacing.finish()["fixture.test"]["reserved"])

    def test_ambiguous_commit_and_cas_rejection_make_no_request(self):
        wire = Mock()
        for error in (subprocess.CalledProcessError(1, "local-fixture-conflict"), TimeoutError("lost acknowledgement")):
            with self.subTest(error=error), self.assertRaises(type(error)):
                self.gate(Clock(), Mock(side_effect=error), wire).send(BASE["feed"])
        wire.assert_not_called()

    def test_crash_during_or_after_request_keeps_interrupted_origin_quarantined(self):
        for crash_during in (False, True):
            with self.subTest(crash_during=crash_during):
                reserve = Mock()
                wire = Mock(return_value=(200, {}, b"fixture"))
                if crash_during:
                    wire.side_effect = SystemExit("fixture runner cancellation")
                gate = self.gate(Clock(), reserve, wire)
                if crash_during:
                    with self.assertRaises(SystemExit):
                        gate.send(BASE["feed"])
                else:
                    gate.send(BASE["feed"])
                # No final checkpoint was saved. A restarted runner can only see the reservation.
                durable = reserve.call_args.args[0]
                first_retry = NOW + timedelta(hours=8)
                restarted = self.gate(Clock(NOW + timedelta(hours=3)), Mock(), wire, ledger=durable)
                with self.assertRaises(edition.PublisherDeferred) as deferred:
                    restarted.send(BASE["feed"])
                self.assertEqual(deferred.exception.reason, "origin-crash-hold")
                wire.assert_called_once()
                # An interrupted request is not repeated within MAX_HOLD; after it, the origin resumes on its own.
                released = Mock(return_value=(304, {}, b""))
                self.gate(Clock(NOW + MAX_HOLD + timedelta(minutes=1)), Mock(), released, ledger=durable).send(BASE["feed"])
                released.assert_called_once()
                # A reconciled, durable result still releases it earlier.
                reconciled = {"fixture.test": {"reserved": False, "at": NOW.isoformat(),
                                               "until": first_retry.isoformat(), "delaySeconds": 0}}
                recovered_wire = Mock(return_value=(304, {}, b""))
                self.gate(Clock(first_retry), Mock(), recovered_wire, ledger=reconciled).send(BASE["feed"])
                recovered_wire.assert_called_once()

    def test_restart_after_durable_reservation_and_before_wire_is_safe(self):
        clock, reserved, wire = Clock(), Mock(), Mock()

        def write_then_pause(state):
            reserved(state)
            clock.advance(301)

        with self.assertRaisesRegex(RuntimeError, "window closed"):
            self.gate(clock, write_then_pause, wire).send(BASE["feed"])
        with self.assertRaises(edition.PublisherDeferred):
            self.gate(clock, Mock(), wire, ledger=reserved.call_args.args[0]).send(BASE["feed"])
        wire.assert_not_called()

    def test_racing_native_and_watchdog_cannot_both_request_from_the_same_parent(self):
        parent = "first"

        def save(_):
            nonlocal parent
            if parent != "first":
                raise subprocess.CalledProcessError(1, "non-fast-forward")
            parent = "winner"

        wire = Mock(return_value=(200, {}, b""))
        native, watchdog = (self.gate(Clock(), save, wire) for _ in range(2))
        native.send(BASE["feed"])
        with self.assertRaises(subprocess.CalledProcessError):
            watchdog.send(BASE["feed"])
        wire.assert_called_once()

    def test_historical_rule_and_new_robots_gate_every_request_on_the_origin(self):
        source = {**BASE, "url": "https://casareshoy.com.ar/", "feed": "https://casareshoy.com.ar/feed/"}
        robots = b"User-agent: *\nCrawl-delay: 3600\n"
        wire = Mock(return_value=(200, {}, robots))
        clock = Clock()
        pacing = self.gate(clock, Mock(), wire, sources=[source])
        pacing.send(source["url"] + "robots.txt")
        with self.assertRaises(edition.PublisherDeferred) as deferred:
            pacing.send(source["feed"])
        due = NOW + timedelta(hours=1) + CLOCK_MARGIN
        self.assertEqual(datetime.fromisoformat(deferred.exception.due), due)
        wire.assert_called_once()
        for endpoint in ("feed/", "category/deportes/feed/", "detalle/", "robots.txt"):
            with self.subTest(endpoint=endpoint), self.assertRaises(edition.PublisherDeferred):
                self.gate(Clock(due - timedelta(seconds=1)), Mock(), wire, sources=[source],
                          ledger=pacing.finish()).send(source["url"] + endpoint)
        recovered = self.gate(Clock(due), Mock(), wire, sources=[source], ledger=pacing.finish())
        recovered.send(source["feed"])
        self.assertEqual(wire.call_count, 2)

    def test_valid_robots_progress_from_only_wire_request_is_saved_as_deferral(self):
        source = next(s for s in edition.read_json(Path(edition.ROOT) / "data/sources.json") if s["id"] == "casares-hoy")
        wire = Mock(return_value=(200, {}, b"User-agent: *\nCrawl-delay: 3600\n"))
        pacing = self.gate(Clock(), Mock(), wire, sources=[source])
        observe = Mock()
        state = edition.collect([source], {source["id"]: {"articles": []}}, NOW, pacing.send, observe=observe)[source["id"]]
        wire.assert_called_once()
        self.assertEqual(state["robotsChecked"], NOW.isoformat())
        self.assertIn("Crawl-delay", state["robotsRules"])
        self.assertNotIn("lastAttempt", state)
        self.assertEqual(observe.call_args.args, ("source-deferred",))
        self.assertEqual(observe.call_args.kwargs["requests"], 1)

    def test_retry_after_and_repeated_failures_are_never_retried_in_the_same_window(self):
        due = NOW + timedelta(hours=3)
        wire = Mock(side_effect=edition.SourceError("HTTP 429", retry_after=due.isoformat(), settle_safe=True))
        first = self.gate(Clock(), Mock(), wire)
        with self.assertRaises(edition.SourceError):
            first.send(BASE["feed"])
        for clock, ledger in ((Clock(), first.finish()), (Clock(due), first.finish())):
            with self.assertRaises(edition.PublisherDeferred):
                self.gate(clock, Mock(), wire, ledger=ledger).send(BASE["feed"])
        wire.assert_called_once()
        second = self.gate(Clock(due + CLOCK_MARGIN), Mock(), wire, ledger=first.finish())
        next_due = due + timedelta(hours=5)
        wire.side_effect = edition.SourceError("HTTP 503", retry_after=next_due.isoformat(), settle_safe=True)
        with self.assertRaises(edition.SourceError):
            second.send(BASE["feed"])
        self.assertEqual(second.finish()["fixture.test"]["until"], (next_due + CLOCK_MARGIN).isoformat())

    def test_retry_after_on_returned_response_applies_to_the_whole_origin(self):
        wire = Mock(return_value=(304, {"Retry-After": "7200"}, b""))
        first = self.gate(Clock(), Mock(), wire)
        first.send(BASE["feed"])
        with self.assertRaises(edition.PublisherDeferred) as error:
            first.send("https://fixture.test/robots.txt")
        self.assertEqual(error.exception.due, (NOW + timedelta(hours=2) + CLOCK_MARGIN).isoformat())
        wire.assert_called_once()

    def test_invalid_empty_duplicate_and_overflow_retry_after_hold_until_max_hold(self):
        for values in (["eventually"], [""], ["0", "233"], ["9" * 64]):
            with self.subTest(values=values):
                headers = Message()
                for value in values:
                    headers["Retry-After"] = value
                wire = Mock(return_value=(304, headers, b""))
                first = self.gate(Clock(), Mock(), wire)
                first.send(BASE["feed"])
                restarted = self.gate(Clock(NOW + timedelta(hours=1)), Mock(), wire, ledger=first.finish())
                with self.assertRaises(edition.PublisherDeferred) as deferred:
                    restarted.send(BASE["feed"])
                self.assertEqual(deferred.exception.reason, "policy-unknown")
                wire.assert_called_once()
                resumed = self.gate(Clock(NOW + MAX_HOLD + CLOCK_MARGIN), Mock(), wire, ledger=first.finish())
                resumed.send(BASE["feed"])
                self.assertEqual(wire.call_count, 2)

    def test_incomplete_http_response_keeps_a_hold_in_same_cycle_and_after_restart(self):
        class LostResponse(HTTPSHandler):
            def https_open(self, request):
                raise URLError(TimeoutError("headers lost"))

        first = self.gate(Clock(), Mock(), edition.fetch)
        with patch.object(edition, "build_opener", side_effect=lambda redirect: build_opener(
                ProxyHandler({}), LostResponse(), redirect)):
            with self.assertRaises(edition.SourceError):
                first.send(BASE["feed"])
        self.assertTrue(first.finish()["fixture.test"]["reserved"])
        wire = Mock(return_value=(304, {}, b""))
        later = self.gate(Clock(NOW + timedelta(hours=1)), Mock(), wire, ledger=first.finish())
        for gate in (first, later):
            with self.assertRaises(edition.PublisherDeferred) as blocked:
                gate.send(BASE["feed"])
            self.assertEqual(blocked.exception.reason, "origin-crash-hold")
        wire.assert_not_called()
        resumed = self.gate(Clock(NOW + MAX_HOLD + timedelta(minutes=1)), Mock(), wire, ledger=first.finish())
        resumed.send(BASE["feed"])
        wire.assert_called_once()

    def test_process_kill_after_real_loopback_request_holds_after_restart(self):
        sent, release = Event(), Event()
        requests = []

        class Stall(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                sent.set()
                release.wait(15)

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Stall)
        serving = Thread(target=server.serve_forever, daemon=True)
        serving.start()
        path = edition.ROOT / ".cache" / f"process-pacing-{uuid4().hex}.json"
        path.parent.mkdir(exist_ok=True)
        fixture = """import json, sys
from datetime import datetime
from pathlib import Path
from urllib.request import ProxyHandler, build_opener
from edition import PublisherDeferred, write_json
from scripts.acquisition_pacing import PublisherPacing
ledger, local, at = Path(sys.argv[1]), sys.argv[2], datetime.fromisoformat(sys.argv[3])
source = {"id": "fixture", "url": "https://fixture.test/"}
def wire(*args, **kwargs):
    with build_opener(ProxyHandler({})).open(local, timeout=20) as response:
        return response.status, response.headers, response.read()
state = json.loads(ledger.read_text()) if ledger.exists() else {}
pacer = PublisherPacing([source], {}, state, lambda proposed: write_json(ledger, proposed), clock=lambda: at, request=wire)
try:
    pacer.send(source["url"] + "feed/")
except PublisherDeferred as held:
    print(held.reason)
"""
        command = [sys.executable, "-c", fixture, str(path), f"http://127.0.0.1:{server.server_port}/publishers"]
        child = None
        try:
            child = subprocess.Popen([*command, NOW.isoformat()], cwd=edition.ROOT,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if not sent.wait(8):
                child.kill()
                self.fail(child.communicate(timeout=5))
            self.assertTrue(json.loads(path.read_bytes())["fixture.test"]["reserved"])
            child.kill()
            child.communicate(timeout=5)
            resumed = subprocess.run([*command, (NOW + timedelta(hours=1)).isoformat()], cwd=edition.ROOT,
                                     timeout=7, capture_output=True, text=True, check=True)
            self.assertEqual(resumed.stdout.strip(), "origin-crash-hold")
            self.assertEqual(requests, ["/publishers"])
            print("One real loopback request before hard process kill; zero requests after separate process restart.")
        finally:
            if child and child.poll() is None:
                child.kill()
                child.communicate(timeout=5)
            release.set()
            server.shutdown()
            server.server_close()
            serving.join(5)
            path.unlink(missing_ok=True)

    def test_restricted_origin_rotates_eligible_work_across_serialized_checkpoints(self):
        source = next(s for s in edition.read_json(edition.ROOT / "data" / "sources.json") if s["id"] == "casares-hoy")
        state = {"casares-hoy": {"articles": []}}
        ledger, trace = {}, []
        for tick in range(14 * 48):
            clock = Clock(NOW + timedelta(minutes=30 * tick))

            def wire(url, **kwargs):
                trace.append((clock.now(), url))
                if url.endswith("/robots.txt"):
                    return 200, {}, b"User-agent: *\nCrawl-delay: 3600\n"
                if url not in {source["feed"], source["recoveryFeed"]}:
                    return 200, {}, b'<meta name="description" content="Actividad en Carlos Casares">'
                day = tick // 48
                return 200, {"ETag": '"fixture"'}, (
                    "<rss><channel><item><title>Fiesta en San Esteban</title>"
                    f'<link>{source["url"]}fixture-{day}/</link>'
                    f"<pubDate>{clock.now().isoformat()}</pubDate>"
                    "</item></channel></rss>").encode()

            pacing = self.gate(clock, Mock(), wire, sources=[source], ledger=ledger, collectors=state)
            prior = state["casares-hoy"].get("lastSuccess")
            state = edition.collect([source], state, clock.now(), pacing.send, scheduled=True,
                                    publisher_delay=pacing.delay_seconds, observe=lambda *_a, **_k: None)
            ledger, state = json.loads(json.dumps([pacing.finish(), state]))
            if trace and trace[-1][0] == clock.now() and trace[-1][1] != source["feed"]:
                self.assertEqual(state["casares-hoy"].get("lastSuccess"), prior)
        counts = Counter("robots" if url.endswith("/robots.txt") else "main" if url == source["feed"]
                         else "recovery" if url == source["recoveryFeed"] else "details" for _, url in trace)
        self.assertGreater(counts["main"], 20)
        self.assertGreaterEqual(counts["recovery"], 12)
        self.assertGreaterEqual(counts["details"], 12)
        self.assertTrue(all((b - a).total_seconds() >= 3600 for (a, _), (b, _) in zip(trace, trace[1:])))
        print("14-day exact collector trace, serialized checkpoints:", dict(counts))

    def test_corrupt_record_and_clock_jump_stop_before_wire(self):
        wire = Mock()
        record = {"at": NOW.isoformat(), "reserved": True, "delaySeconds": 0}
        for malformed in (None, {"fixture.test": {}}, {"fixture.test": {**record, "until": "garbage"}},
                          {"fixture.test": {**record, "until": (NOW + timedelta(hours=1)).isoformat()}}):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                PublisherPacing([BASE], {}, malformed, Mock(), clock=Clock().now, request=wire)
        clock = Clock()
        with self.assertRaisesRegex(ValueError, "clock moved"):
            self.gate(clock, lambda _: setattr(clock, "wall", NOW - timedelta(minutes=5)), wire).send(BASE["feed"])
        wire.assert_not_called()

    def test_code_preparation_keeps_the_reservation_and_incident(self):
        sources, seed, agenda = [edition.read_json(edition.ROOT / "data" / name) for name in
                                 ("sources.json", "seed.json", "agenda.json")]
        ledger = {"casareshoy.com.ar": {"at": NOW.isoformat(), "until": "9999-12-31T23:59:59.999999+00:00",
                                       "reserved": True, "delaySeconds": 3600}}
        saved = {"publisherPacing": ledger, "incidents": ["publisher-pacing-casares-hoy"]}
        result, _, _, _ = production.prepare(sources, seed, agenda, saved, None, NOW, "a" * 40, live=False)
        self.assertEqual(result["publisherPacing"], ledger)
        self.assertIn("publisher-pacing-casares-hoy", result["incidents"])

    def test_seeded_random_schedule_never_contacts_restricted_origin_early(self):
        rng = random.Random(20261207)
        source = {**BASE, "url": "https://casareshoy.com.ar/", "feed": "https://casareshoy.com.ar/feed/"}
        ledger, attempted, now = {}, [], NOW
        for _ in range(120):
            now += timedelta(seconds=rng.randrange(0, 3600))
            gate = self.gate(Clock(now), Mock(), Mock(return_value=(304, {}, b"")), sources=[source], ledger=ledger)
            try:
                gate.send(source["feed"])
            except edition.PublisherDeferred:
                continue
            attempted.append(now)
            ledger = gate.finish()
        self.assertGreater(len(attempted), 10)
        self.assertTrue(all(b - a >= timedelta(hours=1) for a, b in zip(attempted, attempted[1:])))

    def test_production_requires_existing_checkpoint_even_in_code_mode(self):
        for mode in ("code", "live"):
            with self.subTest(mode=mode), patch("sys.argv", ["production.py", mode, "--commit", "a" * 40]), \
                    patch.object(production, "load_checkpoint", return_value=(None, {})), \
                    patch.object(production, "fetch_public") as verify, patch.object(production, "save_checkpoint") as write:
                with self.assertRaisesRegex(RuntimeError, "verified durable checkpoint"):
                    production.main()
            verify.assert_not_called()
            write.assert_not_called()

    def test_wire_path_runs_no_implicit_retry_and_stops_suspension_redirect(self):
        for status, headers, message in ((503, {"Retry-After": "2"}, "HTTP 503"),
                                         (301, {"location": "/suspended.page/1/"}, "hosting suspension page")):
            with self.subTest(status=status):
                calls = []

                class Fixture(HTTPSHandler):
                    def https_open(self, request):
                        calls.append(request.full_url)
                        response = addinfourl(BytesIO(), headers, request.full_url, status)
                        response.msg = "offline fixture"
                        self.response = response
                        return response

                fake = Fixture()
                with patch.object(edition, "build_opener", side_effect=lambda redirect: build_opener(
                        ProxyHandler({}), fake, redirect)):
                    with self.assertRaisesRegex(edition.SourceError, message) as error:
                        edition.fetch(BASE["feed"], single_request=True)
                self.assertEqual(calls, [BASE["feed"]])
                self.assertTrue(fake.response.closed)
                if status == 503:
                    self.assertIsNotNone(error.exception.retry_after)
