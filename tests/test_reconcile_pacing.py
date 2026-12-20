from copy import deepcopy
import json
from datetime import timedelta
from socket import gaierror
import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

import edition
from scripts import production, reconcile_pacing as recovery
from scripts.acquisition_pacing import PublisherPacing, STOP, CLOCK_MARGIN
from tests.test_acquisition import NOW, SOURCES, ROOT, SAMPLE, feed


HOST = "portaleltoro.com"
PARENT = "1" * 40
T = NOW - timedelta(days=1)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.parent = PARENT
        self.state = {"collectors": {}, "publisherPacing": {}, "edition": {"articles": []}}
        for host, delay in [(HOST, 0), ("casareshoy.com.ar", 3600), ("casares.gob.ar", None)]:
            source = next(s for s in SOURCES if s["url"] == f"https://{host}/")
            self.state["collectors"][source["id"]] = {
                "feed": source["feed"], "articles": [], "robotsChecked": T.isoformat(),
                "robotsRules": "User-agent: *\nAllow: /\n"}
            self.state["publisherPacing"][host] = dict(
                at=(T - timedelta(hours=1)).isoformat(), until=STOP.isoformat(),
                reserved=delay is not None, delaySeconds=delay)

    def evidence(self, host):
        blocked = recovery.plan(PARENT, self.state, host, now=NOW)
        self.assertEqual(blocked["status"], "blocked")
        return dict(binding=blocked["binding"], artifact="c"*64, reviewer="fixture",
                    scope="publisher-clears-all-prior-limits-after-deadline-and-confirms-policy",
                    verifiedAt=T.isoformat(), notBefore=T.isoformat())

    def save(self, parent, state):
        if parent != self.parent:
            raise RuntimeError("CAS")
        self.state, self.parent = state, "2"*40

    def apply(self, plan, **kwargs):
        recovery.reconcile(plan, load_checkpoint=lambda: (self.parent, self.state),
                           save_checkpoint=self.save, now=NOW,
                           review=kwargs.get("review", lambda d: d == recovery.digest(plan)))

    def test_reservation_does_not_advance_poll_or_heartbeat(self):
        health = production._health_projection(self.state)
        self.assertNotIn("lastAttempt", health)
        self.assertNotIn("lastEffectiveCycle", health)
        self.state["collectors"]["portal-el-toro"]["lastAttempt"] = (T - timedelta(days=1)).isoformat()
        health = production._health_projection(self.state)
        self.assertEqual(health["lastAttempt"], (T - timedelta(days=1)).isoformat())
        self.assertEqual(health["sourceHealth"]["portal-el-toro"]["holdReason"], "origin-crash-hold")

    def test_binding_evidence_approval_race_and_replay(self):
        initial = deepcopy(self.state)
        evidence = self.evidence(HOST)
        for bad in ({}, dict(evidence, notBefore="yesterday"), dict(evidence, artifact=""),
                    dict(evidence, scope="reset"), self.evidence("casares.gob.ar")):
            self.assertEqual(recovery.plan(PARENT, self.state, HOST, bad, now=NOW)["status"], "blocked")
        plan = recovery.plan(PARENT, self.state, HOST, evidence, now=NOW)
        with self.assertRaises(PermissionError):
            self.apply(plan, review=lambda _: False)
        with self.assertRaises(ValueError):
            self.apply(dict(plan, after={}))
        def race(_):
            self.parent = "3"*40
            return True
        with self.assertRaisesRegex(RuntimeError, "CAS"):
            self.apply(plan, review=race)
        with self.assertRaises(ValueError):
            self.apply(plan)
        self.assertEqual(initial, self.state)
        self.parent = PARENT
        self.apply(plan)
        saved = deepcopy(self.state)
        with self.assertRaises(ValueError):
            self.apply(plan)
        self.assertEqual(saved, self.state)
        self.assertEqual(saved["pacingReconciliations"][0]["plan"], plan)
        for other in ["casareshoy.com.ar", "casares.gob.ar"]:
            self.assertEqual(initial["publisherPacing"][other], saved["publisherPacing"][other])
        self.assertEqual(initial["edition"], saved["edition"])

    def test_policy_and_deadlines(self):
        host = "casares.gob.ar"
        evidence = self.evidence(host)
        collector = self.state["collectors"]["municipalidad"]
        collector["robotsRules"] += "Visit-time: 0300-1200\nRequest-rate: 3/60m 1200-0300\n"
        self.assertEqual(recovery.plan(PARENT, self.state, host, evidence, now=NOW)["status"], "blocked")
        plan = recovery.plan(PARENT, self.state, host, self.evidence(host), now=NOW)
        self.assertEqual(plan["after"]["delaySeconds"], 1200)
        self.assertEqual(plan["after"]["until"], NOW.replace(hour=3, minute=2).isoformat())
        host = "casareshoy.com.ar"
        plan = recovery.plan(PARENT, self.state, host, self.evidence(host), now=NOW)
        self.assertEqual(plan["after"]["until"], (T + timedelta(minutes=62)).isoformat())
        self.state["collectors"]["portal-el-toro"]["detailRetryAfter"] = NOW.isoformat()
        plan = recovery.plan(PARENT, self.state, HOST, self.evidence(HOST), now=NOW)
        self.assertEqual(plan["after"]["until"], (NOW + CLOCK_MARGIN).isoformat())

    def test_reviewed_item_reaches_candidate_with_other_origins_held(self):
        self.apply(recovery.plan(PARENT, self.state, HOST, self.evidence(HOST), now=NOW))
        expected = next(r for r in edition.read_json(ROOT / "tests/fixtures/acquisition-review.json")["records"]
                        if r["source"] == "portal-el-toro" and r["eligible"])
        row = next(r for r in SAMPLE["records"] if r["url"] == expected["url"])
        calls = []
        def wire(url, **kwargs):
            calls.append(url)
            if url.endswith("/robots.txt"):
                return 200, {}, b"User-agent: *\nAllow: /"
            return 200, {}, feed([row, row])
        sources = [s for s in SOURCES if s["id"] in self.state["collectors"]]
        for other in ("casareshoy.com.ar", "casares.gob.ar"):  # keep the other holds within MAX_HOLD
            self.state["publisherPacing"][other]["at"] = (NOW - timedelta(hours=1)).isoformat()
        gate = PublisherPacing(sources, self.state["collectors"], self.state["publisherPacing"],
                               Mock(), clock=lambda: NOW, request=wire)
        seed = edition.read_json(ROOT / "data/seed.json")
        agenda = edition.read_json(ROOT / "data/agenda.json")
        del self.state["edition"]
        baseline = edition.public_edition(sources, edition.seed_state(sources, seed), seed["date"], None)
        state, candidate, _, _ = production.prepare(
            sources, seed, agenda, self.state, baseline, NOW, "b"*40, live=True,
            request=gate.send, clock=lambda: NOW, publisher_pacing=gate)
        self.assertEqual(calls, ["https://portaleltoro.com/robots.txt", "https://portaleltoro.com/feed/"])
        self.assertNotEqual(production.public_hash(baseline), candidate["deployment"]["digest"])
        items = [r for r in candidate["articles"] if r["url"] == expected["url"]]
        self.assertEqual([(r["source"], r["published"]) for r in items], [(expected["source"], expected["date"])])
        self.assertEqual(state["pacingReconciliations"], self.state["pacingReconciliations"])
        self.assertNotIn("confirmedRelease", state)
        health = production._health_projection(state)
        self.assertEqual(health["sourceHealth"]["municipalidad"]["holdReason"], "policy-unknown")
        self.assertNotIn("lastEffectiveCycle", health)

    def test_html_after_review_keeps_cached_rules_and_delay(self):
        host = "casares.gob.ar"
        start = NOW.replace(hour=7)
        self.apply(recovery.plan(PARENT, self.state, host, self.evidence(host), now=NOW))
        source = next(s for s in SOURCES if s["id"] == "municipalidad")
        wire = Mock(return_value=(200, {}, b"<html>"))
        gate = PublisherPacing([source], self.state["collectors"], self.state["publisherPacing"],
                               Mock(), clock=lambda: start, request=wire)
        prior = self.state["collectors"]["municipalidad"]
        # The cached rules stand and the feed waits for the publisher's 20-minute pacing, not forever.
        with self.assertRaises(edition.PublisherDeferred) as error:
            edition.refresh_source(source, prior, start, gate.send)
        self.assertEqual(error.exception.reason, "origin-pacing")
        self.assertEqual(gate.finish()[host]["delaySeconds"], 1200)
        self.assertFalse(gate.finish()[host]["reserved"])
        self.assertNotEqual(gate.finish()[host]["until"], STOP.isoformat())
        self.assertEqual(wire.call_args_list[0].args, ("https://casares.gob.ar/robots.txt",))

    def test_forbidden_listing_retains_valid_robots_without_retry(self):
        source = next(s for s in SOURCES if s["id"] == "ruta5")
        wire = Mock(side_effect=[(200, {}, b"User-agent: *\nAllow: /"),
                                 edition.SourceError("HTTP 403", "blocked", settle_safe=True)])
        prior = edition.seed_state([source], {"articles": []})
        result = edition.collect([source], prior, NOW, wire)["ruta5"]
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["robotsChecked"], NOW.isoformat())
        self.assertFalse(result["lastSuccess"])
        self.assertEqual(wire.call_count, 2)
        self.assertEqual(wire.call_args.args[0], source["feed"])

    def test_direct_dns_vs_proxy_timeout_and_unknown_phase(self):
        url = "https://fixture.invalid/robots.txt"
        for proxies, cause, safe in [({}, gaierror(), True), ({"https":"http://proxy.invalid"}, gaierror(), False),
                                     ({}, TimeoutError(), True), ({}, ConnectionRefusedError(), True),
                                     ({"https": "http://proxy.invalid"}, TimeoutError(), False)]:
            with patch.object(edition, "build_opener", lambda redirect: build_opener(ProxyHandler(proxies), redirect)), \
                 patch.object(edition, "getproxies", return_value=proxies), \
                 patch("socket.create_connection", side_effect=cause) as connect, \
                 self.assertRaises(edition.SourceError) as caught:
                edition.fetch(url, single_request=True)
            connect.assert_called_once()
            self.assertEqual(caught.exception.settle_safe, safe, caught.exception.transport)
        with patch.object(edition, "build_opener", return_value=Mock(handlers=[], open=Mock(
                side_effect=URLError(gaierror())))), self.assertRaises(edition.SourceError) as caught:
            edition.fetch(url, single_request=True)
        self.assertFalse(caught.exception.settle_safe)

    def test_setup_failure_recovers_on_schedule_without_operator(self):
        source = next(s for s in SOURCES if s["id"] == "portal-el-toro")
        expected = next(r for r in edition.read_json(ROOT / "tests/fixtures/acquisition-review.json")["records"]
                        if r["source"] == source["id"] and r["eligible"])
        row = next(r for r in SAMPLE["records"] if r["url"] == expected["url"])
        seed = edition.read_json(ROOT / "data/seed.json")
        agenda = edition.read_json(ROOT / "data/agenda.json")
        baseline = edition.public_edition([source], edition.seed_state([source], seed), seed["date"], None)
        saved = {}
        calls = []
        reservations = []

        def wire(url, **kwargs):
            self.assertTrue(reservations[-1][HOST]["reserved"])
            calls.append(url)
            if len(calls) == 1:
                return edition.fetch(url, **kwargs)
            if url.endswith("/robots.txt"):
                return 200, {}, b"User-agent: *\nAllow: /"
            return 200, {}, feed([row])

        def cycle(minutes):
            nonlocal saved
            now = NOW + timedelta(minutes=minutes)
            gate = PublisherPacing([source], saved.get("collectors", {}), saved.get("publisherPacing", {}),
                                   reservations.append, clock=lambda: now, request=wire)
            state, candidate, _, _ = production.prepare(
                [source], seed, agenda, saved, baseline, now, "b"*40, live=True,
                request=gate.send, clock=lambda: now, publisher_pacing=gate)
            state["publisherPacing"] = gate.finish()
            saved = json.loads(json.dumps(state))
            return candidate

        with patch.object(edition, "build_opener", lambda redirect: build_opener(ProxyHandler({}), redirect)), \
             patch.object(edition, "getproxies", return_value={}), \
             patch("socket.create_connection", side_effect=TimeoutError()) as connect:
            self.assertIsNone(cycle(0))
            connect.assert_called_once()
        self.assertFalse(saved["publisherPacing"][HOST]["reserved"])
        self.assertEqual(saved["collectors"][source["id"]]["failures"], 1)
        cycle(119)
        self.assertEqual(len(reservations), 1)
        self.assertEqual(len(calls), 1)
        candidate = cycle(120)
        self.assertEqual(len(reservations), 2)
        self.assertEqual(calls, ["https://portaleltoro.com/robots.txt"] * 2 + [source["feed"]])
        self.assertEqual(saved["collectors"][source["id"]]["failures"], 0)
        self.assertEqual([a["published"] for a in candidate["articles"] if a["url"] == expected["url"]],
                         [expected["date"]])
        self.assertNotIn("pacingReconciliations", saved)

    def test_timeout_after_socket_setup_cannot_clear_by_exception_type(self):
        for stage in ("connect", "send", "headers"):
            with self.subTest(stage=stage):
                sock = Mock()
                context = Mock()
                context.wrap_socket.return_value = sock
                if stage == "connect":
                    context.wrap_socket.side_effect = TimeoutError()
                elif stage == "send":
                    sock.sendall.side_effect = TimeoutError()
                else:
                    sock.makefile.return_value.readline.side_effect = TimeoutError()
                def opener(redirect):
                    return build_opener(ProxyHandler({}), edition.HTTPSHandler(context=context), redirect)
                with patch.object(edition, "build_opener", opener), \
                     patch.object(edition, "getproxies", return_value={}), \
                     patch("socket.create_connection", return_value=sock), \
                     self.assertRaises(edition.SourceError) as caught:
                    edition.fetch("https://fixture.invalid/robots.txt", single_request=True)
                self.assertEqual(caught.exception.transport["phase"], stage)
                self.assertFalse(caught.exception.settle_safe)


    def test_setup_failure_stops_same_origin_queue_and_preserves_stricter_policy(self):
        for host, minutes in [(HOST, 7), ("casareshoy.com.ar", 62)]:
            with self.subTest(host=host):
                source = next(s for s in SOURCES if s["url"] == f"https://{host}/")
                wire = Mock(side_effect=edition.SourceError("setup failed", settle_safe=True,
                                                            transport={"delivery": "no-wire"}))
                gate = PublisherPacing([source], {}, {}, Mock(), clock=lambda: NOW, request=wire)
                with self.assertRaises(edition.SourceError):
                    gate.send(source["url"] + "first")
                with self.assertRaises(edition.PublisherDeferred):
                    gate.send(source["url"] + "second")
                wire.assert_called_once()
                self.assertEqual(gate.finish()[host]["until"], (NOW + timedelta(minutes=minutes)).isoformat())
