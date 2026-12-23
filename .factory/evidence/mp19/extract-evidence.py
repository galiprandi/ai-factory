#!/usr/bin/env python3
"""MP-19 operator evidence extraction helper. Reads public bus/CLI state; never mutates machinery."""
import json, subprocess, sys, shutil
from pathlib import Path

ROOT=Path('.').resolve()
EV=ROOT/'.factory/evidence/mp19'
STATE=ROOT/'.factory/dispatcher-state/mp19'

def run(cmd, outpath=None, env=None):
    r=subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True,timeout=30,env=env)
    if outpath:
        outpath.write_text(r.stdout + (('\n--- stderr ---\n'+r.stderr) if r.stderr else ''),encoding='utf-8')
    if r.returncode: raise SystemExit(f'command failed {cmd}: {r.stderr[:500]}')
    return r.stdout

def main():
    if len(sys.argv)<2:
        raise SystemExit('usage: extract-evidence.py <chain-root[:label]> [...]')
    import os
    env=dict(os.environ); env['AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS']='lenovo.local:9092'
    tail=run([str(ROOT/'.venv/bin/python'),'scripts/events/event_cli.py','tail','-n','250','ai-factory.events.v1'],EV/'bus-tail-final.jsonl',env)
    rows=[]
    for line in tail.splitlines():
        try: rows.append(json.loads(line))
        except json.JSONDecodeError: pass
    for arg in sys.argv[1:]:
        root,label=(arg.split(':',1)+[arg])[:2] if ':' in arg else (arg,arg)
        outdir=EV/label; outdir.mkdir(parents=True,exist_ok=True)
        chain=[]
        for row in rows:
            decoded=row.get('decoded') or {}
            doc=decoded.get('document') or decoded.get('envelope') or row.get('document') or row.get('envelope') or {}
            if doc.get('correlationid')!=root: continue
            chain.append({
              'offset':row.get('offset'),'time':doc.get('time'),'type':doc.get('type'),'id':doc.get('id'),
              'causationid':doc.get('causationid'),'actor':doc.get('actor'),'subject':doc.get('subject'),
              'data':doc.get('data')})
        (outdir/'causal-chain.json').write_text(json.dumps(chain,indent=2,sort_keys=True)+'\n',encoding='utf-8')
        # copy lifecycle receipts whose machine content or filename is causally tied to this chain
        for f in sorted((STATE/'job-logs').glob('*.json')):
            if f.name.endswith(('.delivery.json','.audit.json','.merger.json')):
                try: doc=json.loads(f.read_text(encoding='utf-8'))
                except Exception: continue
                text=json.dumps(doc,sort_keys=True)
                if root in f.name or root in text:
                    dest=outdir/f.name
                    shutil.copyfile(f,dest)
    proj=run([str(ROOT/'.venv/bin/python'),'scripts/events/event_cli.py','query','ai-factory.events.v1','--database','.factory/projections/mp19-work-items.sqlite'],EV/'projection-final.txt',env)
    print(json.dumps({'chains':[x for x in sys.argv[1:]],'bus_rows':len(rows),'projection_rows':len(proj.splitlines())}))

if __name__=='__main__': main()
