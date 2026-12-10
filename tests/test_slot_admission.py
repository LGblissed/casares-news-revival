from datetime import UTC, datetime, timedelta
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from scripts import production
from scripts.slot_admission import claim, slot_at


NOW = datetime(2026, 12, 10, 12, 13, tzinfo=UTC)
SLOT = 1796904780000
PARENT = "a" * 40
COMMIT = "b" * 40


class SlotAdmission(unittest.TestCase):
    def test_utc_boundary_and_replay(self):
        self.assertEqual(slot_at(NOW), SLOT)
        for seconds in (-900, -1, 0, 899):
            clock = NOW + timedelta(seconds=seconds)
            slot, state, reason = claim({"collectors": {"feed": ["saved"]}}, clock, str(SLOT))
            self.assertEqual((slot, reason), (SLOT, "claimed"))
            self.assertEqual(state["collectors"], {"feed": ["saved"]})
            self.assertEqual(claim(state, clock, str(SLOT)), (SLOT, None, "slot-already-claimed"))
        for seconds in (-901, 900, 1800):
            self.assertEqual(claim({}, NOW + timedelta(seconds=seconds), str(SLOT))[2], "watchdog-slot-expired")

    def test_corrupt_or_future_state_and_bad_inputs_fail_closed(self):
        for previous in (None, True, -1, "1", SLOT + 1, SLOT + 1_800_000):
            with self.subTest(previous=previous), self.assertRaises(ValueError):
                claim({"lastAcquisitionSlot": previous}, NOW)
        for requested in ("", "1", f"{SLOT}x", f"0{SLOT}"):
            with self.subTest(requested=requested), self.assertRaises(ValueError):
                claim({}, NOW, requested)

    def test_normal_cli_exits_before_public_or_source_io_for_spent_or_stale_slot(self):
        for previous, requested in ((SLOT, str(SLOT)), (0, str(SLOT - 1_800_000))):
            with self.subTest(previous=previous), patch.object(sys, "argv", ["production.py", "live", "--commit", COMMIT]), \
                    patch.dict(production.os.environ, {"CASARES_WATCHDOG_ID": "fixture", "CASARES_WATCHDOG_SLOT": requested}), \
                    patch.object(production, "datetime", Mock(now=Mock(return_value=NOW))), \
                    patch.object(production, "load_checkpoint", return_value=(PARENT, {"lastAcquisitionSlot": previous})), \
                    patch.object(production, "save_checkpoint") as save, patch.object(production, "fetch_public") as public, \
                    patch.object(production, "prepare") as prepare, patch.object(production, "github_outputs") as outputs:
                production.main()
                save.assert_not_called()
                public.assert_not_called()
                prepare.assert_not_called()
                self.assertEqual(outputs.call_args.args[0]["publish"], "false")

    def test_cas_loss_disallows_all_external_effects(self):
        with patch.object(sys, "argv", ["production.py", "live", "--commit", COMMIT]), \
                patch.dict(production.os.environ, {"CASARES_WATCHDOG_ID": "", "CASARES_WATCHDOG_SLOT": ""}), \
                patch.object(production, "datetime", Mock(now=Mock(return_value=NOW))), \
                patch.object(production, "load_checkpoint", return_value=(PARENT, {"collectors": {"x": {}}})), \
                patch.object(production, "save_checkpoint", side_effect=subprocess.CalledProcessError(1, "fixture")) as save, \
                patch.object(production, "fetch_public") as public, patch.object(production, "prepare") as prepare:
            with self.assertRaises(subprocess.CalledProcessError):
                production.main()
            save.assert_called_once_with(PARENT, {"collectors": {"x": {}}, "lastAcquisitionSlot": SLOT})
            public.assert_not_called()
            prepare.assert_not_called()
