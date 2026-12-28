"""Real official desktop worker + upstream FakeGame + UDP canonical/HUD transport.
This is deliberately not an Android/game test; FakeGame uses the same engine.
"""
import json, os, selectors, socket, subprocess, sys, tempfile, time
from pathlib import Path
from mobile_agent import prepare
from sts_bridge.tests.fake_game import FakeGame

root=Path(os.environ['APOTHEOSIS_UPSTREAM']).resolve()
with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as hud:
    hud.bind(('127.0.0.1',0)); port=hud.getsockname()[1]
    out=Path(d)/'session'; prepare(root,out,port)
    f=FakeGame(stop='none',final_act=True,mod=26,autoplay=False)
    # Simulate a HUMAN starting a run before the advisor joins; the child never sends start.
    f.send('start IRONCLAD 20 7'); msg=f.recv(); assert msg['in_game']
    with subprocess.Popen([sys.executable,'-u','-m','mobile_agent','run',str(root),str(out),str(port),'--allow-autoplay'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        s=selectors.DefaultSelector(); s.register(p.stdout,selectors.EVENT_READ,'stdout'); s.register(hud,selectors.EVENT_READ,'hud')
        commands=[]; datagrams=[]; buf=b''; deadline=time.monotonic()+45; saw_hint=False; saw_canon=False; autoplay_commands=[]
        def reply(obj):
            p.stdin.write((json.dumps(obj)+'\n').encode()); p.stdin.flush()
        try:
            while time.monotonic()<deadline and len(autoplay_commands)<8:
                if p.poll() is not None: break
                # Canonical requests must be accepted before the next state reply.
                for key,_ in sorted(s.select(0.25),key=lambda kv:0 if kv[0].data=='hud' else 1):
                    if key.data=='hud':
                        obj=json.loads(hud.recv(65536)); datagrams.append(obj)
                        if 'canon' in obj:
                            f.canon_request(obj); saw_canon=True
                        # Advisor payload shape is from actual upstream sender. Capture
                        # only nonempty action hints, not generic listening/status lines.
                        if obj.get('adv') and obj['adv'].get('marks') and not saw_hint:
                            assert obj['adv'].get('auto') is False
                            saw_hint=True
                            print('first real model recommendation',obj['adv']['marks'],flush=True)
                            f.autoplay=True  # simulated explicit user P toggle
                    else:
                        b=os.read(p.stdout.fileno(),65536)
                        if not b: break
                        buf+=b
                        while b'\n' in buf:
                            raw,buf=buf.split(b'\n',1); command=raw.decode(); commands.append(command)
                            if command=='ready': reply(msg); continue
                            if command!='state' and not command.startswith('wait '):
                                assert saw_hint,command
                                assert command.split()[0] in {'play','choose','proceed','end','potion','skip','confirm','cancel','click','key'},command
                                autoplay_commands.append(command)
                            f.send(command); answer=f.recv(); assert answer is not None
                            reply(answer)
            print(json.dumps({'canon_request':saw_canon,'hint':saw_hint,'autoplay_commands':autoplay_commands,'commands':commands[:12],'hud_keys':[list(a) for a in datagrams[:12]],'hud_tail':datagrams[-2:]},ensure_ascii=False),flush=True)
            assert saw_canon,'canonical synchronization was not requested'
            assert saw_hint,'no actual advisor hint received'
            assert len(autoplay_commands)>=8,'no sufficient autoplay decisions after explicit toggle'
        finally:
            p.stdin.close()
            try: p.wait(timeout=8)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
            print('result:',(out/'result.json').read_text() if (out/'result.json').exists() else 'missing')
            print('agent log:',(out/'agent.log').read_text()[-3500:] if (out/'agent.log').exists() else p.stderr.read().decode()[:3500])
