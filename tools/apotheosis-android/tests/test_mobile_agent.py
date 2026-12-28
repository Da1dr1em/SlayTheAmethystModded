from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mobile_agent import MobileLink, UnsafeCommand, make_job, prepare, verify_models, reference_subset
from sts_bridge import agent

ROOT = Path(os.environ['APOTHEOSIS_UPSTREAM']).resolve()


def state(**kw):
    gs = {'class':'IRONCLAD','seed':-71,'ascension_level':20,'selfsts':{'version':26,'autoplay':False,'final_act':True}}
    gs.update(kw)
    return {'in_game':True,'ready_for_command':True,'available_commands':['play','choose','end','potion'],'game_state':gs}


class SessionTests(unittest.TestCase):
    def test_prepare_canonical_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'session'
            prepare(ROOT,out,43890)
            j=json.loads((out/'session.json').read_text())
            self.assertIn('-Dselfsts.autoplay=off',j['jvm_args'])
            self.assertFalse(any('continue=' in x or 'portal=' in x for x in j['jvm_args']))
            self.assertTrue((out/'canonical_fields.json').stat().st_size > 1000)
            with self.assertRaises(FileExistsError): prepare(ROOT,out,43890)

    def test_job_real_seed_and_ascension(self):
        job=make_job(state(),ROOT,Path('/tmp/isolated'),43890)
        self.assertTrue(job['attach'])
        self.assertTrue(job['advisor'])
        self.assertEqual(job['seed_long'],-71)
        self.assertEqual(job['ascension'],20)
        self.assertEqual(job['search'],'off')
        self.assertFalse(job['predict'])
        self.assertFalse(job['rng_fix'])
        self.assertFalse(job.get('open_portal',False))

    def test_display_profiles_do_not_change_policy(self):
        jobs = [make_job(state(),ROOT,Path('/tmp/isolated'),43890,profile=profile) for profile in ('policy','map','full')]
        self.assertNotIn('w_model',jobs[0]); self.assertNotIn('v_model',jobs[0])
        self.assertIn('w_model',jobs[1]); self.assertNotIn('v_model',jobs[1])
        self.assertIn('w_model',jobs[2]); self.assertIn('v_model',jobs[2])
        self.assertEqual({j['model'] for j in jobs},{str(ROOT/'models/pi3c10')})
        self.assertTrue(all(j['search']=='off' for j in jobs))
        with self.assertRaises(ValueError): make_job(state(),ROOT,Path('/tmp/isolated'),43890,profile='bad')
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'models';p.mkdir();(p/'pi3c10').symlink_to(ROOT/'models/pi3c10',target_is_directory=True)
            verify_models(Path(d),'policy')
            with self.assertRaises(FileNotFoundError): verify_models(Path(d),'map')

    def test_reference_subset_identity(self):
        import numpy as np
        path=ROOT/'models/pi3c10/parity.npz'
        rows,sub=reference_subset(path)
        with np.load(path) as original:
            for k,array in sub.items():
                np.testing.assert_array_equal(array,original[k][list(rows)])

    def test_menu_and_other_character_do_not_attach(self):
        self.assertIsNone(make_job({'in_game':False},ROOT,Path('/tmp/isolated'),43890))
        self.assertIsNone(make_job(state(**{'class':'DEFECT'}),ROOT,Path('/tmp/isolated'),43890))

    def test_reject_old_or_autoplay_bridge_at_attach(self):
        for mod in ({'version':22,'autoplay':False,'final_act':True},{'version':26,'autoplay':True,'final_act':True}):
            with self.assertRaises(ValueError): make_job(state(selfsts=mod),ROOT,Path('/tmp/isolated'),43890)

    def test_read_only_command_guard(self):
        link=MobileLink.__new__(MobileLink)
        link.allow_autoplay=False
        link.identity=(-71,20)
        link.current=state()
        with patch.object(agent.Link,'send') as send:
            for command in ('start IRONCLAD 20 1','play 1','choose 1','exit','wait 999','state\nplay 1','continue'):
                with self.assertRaises(UnsafeCommand): link.send(command)
            link.send('state'); link.send('wait 30')
            self.assertEqual([x.args[0] for x in send.call_args_list],['state','wait 30'])

    def test_opt_in_requires_live_user_toggle(self):
        link=MobileLink.__new__(MobileLink)
        link.allow_autoplay=True
        link.identity=(-71,20)
        link.current=state()
        with patch.object(agent.Link,'send') as send:
            with self.assertRaises(UnsafeCommand): link.send('play 1')
            link.current['game_state']['selfsts']['autoplay']=True
            for cmd in ('key ESCAPE','click Left 10 20'):
                with self.assertRaises(UnsafeCommand): link.send(cmd)
            link.current['ready_for_command']=False
            with self.assertRaises(UnsafeCommand): link.send('play 1')
            link.current['ready_for_command']=True
            link.current['game_state']['seed']=99
            with self.assertRaises(UnsafeCommand): link.send('play 1')
            link.current['game_state']['seed']=-71
            link.send('play 1')
            with self.assertRaises(UnsafeCommand): link.send('play 1')  # no second action without fresh state
            with self.assertRaises(UnsafeCommand): link.send('start IRONCLAD 20 1')
            with self.assertRaises(UnsafeCommand): link.send('exit')
            self.assertEqual(send.call_args.args,('play 1',))

    def test_real_process_menu_then_eof(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'session'
            prepare(ROOT,out,43890)
            p=subprocess.Popen([sys.executable,'-m','mobile_agent','run',str(ROOT),str(out),'43890'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                stdout, stderr=p.communicate(json.dumps({'in_game':False,'ready_for_command':True})+'\n',timeout=15)
                self.assertEqual(stdout.splitlines(),['ready','state'],stderr)
                self.assertEqual(p.returncode,1)
                self.assertIn('closed stdin',json.loads((out/'result.json').read_text())['why'])
                self.assertFalse((out/'job.json').exists())
            finally:
                if p.poll() is None: p.kill(); p.wait()


if __name__=='__main__': unittest.main()
