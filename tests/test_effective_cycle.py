from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import Mock, patch
from scripts import effective_cycle as e, production as p

NOW = '2026-12-07T23:48:00+00:00'
IDENTITY = dict(commit='a'*40, digest='b'*64, manifestSha256='c'*64, run='41', attempt='1', checkpoint='d'*40)
OUTCOME = dict(commit='a'*40, digest='b'*64, collectionRequested=True, collectionOutcome='partial', acquisition='degraded', polledSources={'one':'unchanged'}, deferredSources=['two'])
DEFERRALS = {'two': {'reason':'minimum-interval', 'at':NOW, 'due':'2026-12-08T00:00:00+00:00'}}

class HeartbeatTests(unittest.TestCase):
    def prepare(self, **kw):
        return e.prepared({**OUTCOME, **kw}, ['one','two'], '41','1',NOW,DEFERRALS)
    def test_partial_with_justified_deferral(self):
        h = self.prepare(); self.assertEqual(h['collectionOutcome'],'partial')
        s=e.finish({},h,IDENTITY,NOW); self.assertEqual(s['lastEffectiveCycle']['verification'],'exact-bundle')
    def test_all_failure_not_effective(self):
        self.assertIsNone(self.prepare(collectionOutcome='failed'))
    def test_nonlive_not_effective(self):
        self.assertIsNone(self.prepare(collectionRequested=False))
    def test_missing_source_not_effective(self):
        self.assertIsNone(self.prepare(deferredSources=[]))
    def test_bad_deferral_not_effective(self):
        self.assertIsNone(e.prepared(OUTCOME,['one','two'],'41','1',NOW,{}))
        self.assertIsNone(e.prepared(OUTCOME,['one','two'],'41','1',NOW,{'two':{**DEFERRALS['two'],'due':NOW}}))
    def test_wrong_identity_or_manifest_not_effective(self):
        for rel in [{**IDENTITY,'digest':'d'*64},{**IDENTITY,'manifestSha256':None}]:
            self.assertEqual(e.finish({},self.prepare(),rel,NOW),{})
    def test_stale_completion_cannot_regress(self):
        late='2026-12-08T00:00:00+00:00'; s=e.finish({},self.prepare(),IDENTITY,late)
        self.assertEqual(e.finish(s,self.prepare(),IDENTITY,NOW),s)
    def test_clock_regression_fails(self):
        with self.assertRaises(ValueError): e.finish({},self.prepare(),IDENTITY,'2026-12-07T23:47:00+00:00')
    def test_finalizer_only_promotes_matching_prepared_record(self):
        saved={'pendingRelease':{**IDENTITY,'effectiveCycle':self.prepare()},'edition':{},'collectors':{},'incidents':[]}
        snapshot={'deployment':{**IDENTITY,'publishedAt':NOW}}
        with patch.dict(os.environ,{'GITHUB_RUN_ID':'41','GITHUB_RUN_ATTEMPT':'1'}),patch.object(p,'load_checkpoint',return_value=('d'*40,saved)),patch.object(p,'verify_public_bundle',return_value=snapshot),patch.object(p,'save_checkpoint',return_value='e'*40) as save:
            receipt = f"github-pages-41-1:{IDENTITY['commit']}:{IDENTITY['digest']}:{IDENTITY['manifestSha256']}:{IDENTITY['checkpoint']}"
            p.confirm_release(IDENTITY['commit'], IDENTITY['digest'], IDENTITY['manifestSha256'], receipt, Mock(),
                              expected_checkpoint=IDENTITY['checkpoint'])
            self.assertIn('lastEffectiveCycle',save.call_args.args[1])
    def test_reconciliation_is_not_fresh_acquisition(self):
        snapshot={'deployment':{**IDENTITY,'publishedAt':NOW}}
        saved={'pendingRelease':{**IDENTITY,'effectiveCycle':self.prepare()}}
        with patch.object(p,'verify_public_bundle',return_value=snapshot):
            state,_,verdict=p.reconcile_release(saved,snapshot,Mock())
        self.assertEqual(verdict, 'observed')
        self.assertEqual(state, saved)
        self.assertNotIn('lastEffectiveCycle', state)
