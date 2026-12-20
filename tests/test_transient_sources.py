"""Transient publisher refusals cost one run, never days, and never need a person to clear."""
from datetime import timedelta
import unittest
from unittest.mock import Mock

import edition
from scripts import production
from scripts.acquisition_pacing import KNOWN_FLOORS, MAX_HOLD, STOP, PublisherPacing, expire_holds
from tests.test_acquisition import NOW, SOURCES

MUNI = next(s for s in SOURCES if s["id"] == "municipalidad")
ROBOTS = MUNI["url"] + "robots.txt"
EMPTY_FEED = b"<rss><channel><title>t</title><link>https://casares.gob.ar/</link><description>d</description></channel></rss>"
CHALLENGE = b'<!DOCTYPE html>\n<html lang="en">\n<head>\n  <meta charset="utf8">\n<title>Checking</title>'


def wire(robots, feed=(200, {}, EMPTY_FEED)):
    def respond(url, **kwargs):
        result = robots if url == ROBOTS else feed
        if isinstance(result, Exception):
            raise result
        return result
    return Mock(side_effect=respond)


class TransientSourceTests(unittest.TestCase):
    def cached(self, **extra):
        return {"feed": MUNI["feed"], "robotsRules": "User-agent: *\nAllow: /\n",
                "robotsChecked": (NOW - timedelta(days=1)).isoformat(), "articles": [], **extra}

    def test_html_page_detection(self):
        self.assertTrue(edition.html_page(CHALLENGE))
        self.assertTrue(edition.html_page(b"\xef\xbb\xbf  <HTML><body>blocked</body></HTML>"))
        self.assertTrue(edition.html_page(b"<head><meta charset=utf8></head><html>"))
        self.assertFalse(edition.html_page(EMPTY_FEED))
        self.assertFalse(edition.html_page(b'<?xml version="1.0"?><rss version="2.0"><channel/></rss>'))

    def test_challenge_page_in_place_of_feed_is_temporary(self):
        with self.assertRaises(edition.SourceError) as error:
            edition.parse_feed(CHALLENGE, MUNI, NOW)
        self.assertEqual(error.exception.status, "unavailable")
        self.assertEqual(error.exception.transport["reason"], "html-instead-of-feed")

    def test_unreadable_robots_keeps_cached_rules_and_still_reads_the_feed(self):
        for robots in [(200, {}, CHALLENGE), (429, {}, b""), (503, {}, b""),
                       edition.SourceError("HTTP 415", "unavailable", settle_safe=True)]:
            with self.subTest(robots=robots if isinstance(robots, tuple) else str(robots)):
                previous = self.cached()
                request = wire(robots)
                result = edition.refresh_source(MUNI, previous, NOW, request)
                self.assertEqual([c.args[0] for c in request.call_args_list], [ROBOTS, MUNI["feed"]])
                self.assertEqual(result["robotsRules"], previous["robotsRules"])
                # The check is not marked done, so the next run reads robots.txt again.
                self.assertEqual(result["robotsChecked"], previous["robotsChecked"])

    def test_without_cached_rules_an_unreadable_robots_is_a_temporary_failure(self):
        for robots in [(200, {}, CHALLENGE), (429, {}, b"")]:
            with self.subTest(robots=robots[0]):
                request = wire(robots)
                with self.assertRaises(edition.SourceError) as error:
                    edition.refresh_source(MUNI, {}, NOW, request)
                self.assertEqual(error.exception.status, "unavailable")
                request.assert_called_once()

    def test_robots_that_forbid_or_block_are_still_respected(self):
        request = wire((200, {}, b"User-agent: *\nDisallow: /\n"))
        with self.assertRaises(edition.SourceError) as error:
            edition.refresh_source(MUNI, self.cached(), NOW, request)
        self.assertEqual(error.exception.status, "blocked")
        request.assert_called_once()
        request = wire(edition.SourceError("HTTP 403", "blocked", settle_safe=True))
        with self.assertRaises(edition.SourceError) as error:
            edition.refresh_source(MUNI, self.cached(), NOW, request)
        self.assertEqual(error.exception.status, "blocked")
        request.assert_called_once()

    def test_open_ended_holds_expire_after_max_hold(self):
        old, recent = NOW - MAX_HOLD - timedelta(minutes=1), NOW - timedelta(hours=1)
        week = (NOW + timedelta(days=7)).isoformat()
        ledger = {
            "portaleltoro.com": {"reserved": False, "at": old.isoformat(), "until": STOP.isoformat(),
                                 "delaySeconds": None, "robotsFault": True, "priorDelay": 0},
            "casareshoy.com.ar": {"reserved": True, "at": old.isoformat(), "until": STOP.isoformat(), "delaySeconds": None},
            "casares.gob.ar": {"reserved": True, "at": recent.isoformat(), "until": STOP.isoformat(), "delaySeconds": 1200},
            "casaresonline.com.ar": {"reserved": False, "at": recent.isoformat(), "until": week, "delaySeconds": 0},
        }
        settled = expire_holds(ledger, NOW)
        toro = settled["portaleltoro.com"]
        self.assertEqual((toro["reserved"], toro["delaySeconds"]), (False, 0))
        self.assertEqual(toro["until"], (old + MAX_HOLD).isoformat())
        self.assertNotIn("robotsFault", toro)
        self.assertEqual(settled["casareshoy.com.ar"]["delaySeconds"], KNOWN_FLOORS["casareshoy.com.ar"])
        self.assertFalse(settled["casareshoy.com.ar"]["reserved"])
        # A recent hold and a valid seven-day Retry-After stand unchanged.
        self.assertEqual(settled["casares.gob.ar"], ledger["casares.gob.ar"])
        self.assertEqual(settled["casaresonline.com.ar"], ledger["casaresonline.com.ar"])

    def test_live_el_toro_hold_from_production_state_resumes(self):
        # The hold recorded in casares-state on 2026-12-19 after robots.txt returned HTML.
        at = "2026-12-19T19:48:54.415972+00:00"
        ledger = {"portaleltoro.com": {"reserved": False, "at": at, "until": STOP.isoformat(),
                                       "delaySeconds": None, "robotsFault": True, "priorDelay": 0}}
        toro = next(s for s in SOURCES if s["id"] == "portal-el-toro")
        previous = {toro["id"]: {"feed": toro["feed"], "robotsRules": "User-agent: *\nDisallow:\n"}}
        later = edition.datetime.fromisoformat(at) + MAX_HOLD + timedelta(minutes=5)
        request = Mock(return_value=(304, {}, b""))
        gate = PublisherPacing([toro], previous, ledger, Mock(), clock=lambda: later, request=request)
        gate.send(toro["feed"])
        request.assert_called_once()
        self.assertFalse(gate.finish()["portaleltoro.com"]["until"].startswith("9999-"))

    def test_incidents_need_two_dark_days_or_eight_failures(self):
        def incidents(**state):
            found, _ = production.health([MUNI], {MUNI["id"]: {"status": "unavailable", **state}}, 0, NOW)
            return found
        self.assertFalse(incidents(failures=3, lastSuccess=(NOW - timedelta(hours=30)).isoformat()))
        self.assertTrue(incidents(failures=1, lastSuccess=(NOW - timedelta(hours=49)).isoformat()))
        self.assertTrue(incidents(failures=8, lastSuccess=(NOW - timedelta(hours=10)).isoformat()))
        # An unreadable response means a layout change: it still alerts after three.
        found, _ = production.health([MUNI], {MUNI["id"]: {"status": "invalid", "failures": 3}}, 0, NOW)
        self.assertTrue(found)


if __name__ == "__main__":
    unittest.main()
