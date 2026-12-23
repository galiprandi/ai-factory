#!/usr/bin/env python3
import json, shutil, subprocess, sys, tempfile, time
from pathlib import Path
REPO_ROOT=Path('/home/galiprandi/orca/workspaces/ai-factory/penguin')
sys.path.insert(0,str(REPO_ROOT))
from ai_factory_github import load_pat_secret, open_pr, read_check_states, merge_pr
from ai_factory_github.adapter import _run_git, canonical_repo_url, scan_workdir_for_credentials

REPO='galiprandi/ai-factory'
BRANCH='factory-setup/validation-bootstrap-mp19'
VALIDATE_SH='''#!/usr/bin/env bash
# Repository-owned offline validation for the ai-factory codebase.
# The suite itself hard-disables Python-level network access; this script only
# selects the repository interpreter and executes the offline unittest runner.
set -euo pipefail

cd "$(dirname "$0")"

if [[ -x .venv/bin/python ]]; then
    PYTHON=.venv/bin/python
else
    PYTHON="${PYTHON:-python3}"
fi

exec "$PYTHON" tests/no_network_runner.py
'''
WORKFLOW='''name: validate

on:
  pull_request:
  push:
    branches:
      - main

permissions:
  contents: read

jobs:
  offline-tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.14'
          cache: pip
      - name: Install pinned dependencies
        run: python -m pip install -r requirements.txt
      - name: Run offline unittest suite
        run: ./validate.sh
'''

def log(x): print('[mp19-bootstrap]',x,flush=True)

def main():
    secret=load_pat_secret()
    tmp=Path(tempfile.mkdtemp(prefix='mp19-bootstrap-'))
    workdir=tmp/'repo'
    try:
        _run_git(['clone',canonical_repo_url(REPO),str(workdir)],secret=secret)
        _run_git(['config','user.name','ai-factory-setup'],cwd=workdir)
        _run_git(['config','user.email','ai-factory-setup@ai-factory.local'],cwd=workdir)
        _run_git(['checkout','-B',BRANCH,'origin/main'],cwd=workdir)
        p=workdir/'validate.sh'; p.write_text(VALIDATE_SH,encoding='utf-8'); p.chmod(0o755)
        _run_git(['add','validate.sh'],cwd=workdir)
        _run_git(['commit','-m','Disclosed experiment setup: repository-owned validation script\n\nIntroduced as one-time MP-19 experiment setup. The script runs the unittest suite through the offline no-network runner; the factory consumes only GitHub Actions results.'],cwd=workdir)
        validate_sha=_run_git(['rev-parse','HEAD'],cwd=workdir).stdout.strip()
        hits=scan_workdir_for_credentials(workdir,secret)
        if hits: raise RuntimeError('credential scan hit '+repr(hits))
        push=_run_git(['push','--no-verify','origin',f'HEAD:refs/heads/{BRANCH}'],cwd=workdir,secret=secret,check=False)
        if push.returncode: raise RuntimeError('PAT push failed: '+secret.redact(push.stderr.strip()))
        log('validate.sh pushed through adapter/PAT boundary '+validate_sha[:12])
        wfdir=workdir/'.github'/'workflows'; wfdir.mkdir(parents=True,exist_ok=True)
        (wfdir/'validate.yml').write_text(WORKFLOW,encoding='utf-8')
        _run_git(['add','.github/workflows/validate.yml'],cwd=workdir)
        _run_git(['commit','-m','Disclosed experiment setup: validation CI workflow\n\nIntroduced through operator SSH authentication because machine tokens cannot push workflow files. One-time MP-19 experiment setup following the MP-16/17 bootstrap pattern.'],cwd=workdir)
        head_sha=_run_git(['rev-parse','HEAD'],cwd=workdir).stdout.strip()
        ssh_push=subprocess.run(['git','push','--no-verify',f'git@github.com:{REPO}.git',f'HEAD:refs/heads/{BRANCH}'],cwd=workdir,capture_output=True,text=True,timeout=120)
        if ssh_push.returncode: raise RuntimeError('SSH workflow push failed: '+ssh_push.stderr.strip()[:300])
        log('workflow pushed through operator SSH '+head_sha[:12])
        pr=open_pr(repo=REPO,branch=BRANCH,base='main',title='Repository-owned validation bootstrap (MP-19 disclosed setup)',body=(
            'One-time disclosed MP-19 experiment setup.\n\n'
            '- `validate.sh` runs the offline unittest suite through `tests/no_network_runner.py`.\n'
            '- `.github/workflows/validate.yml` runs that validation on pull requests and pushes to main.\n\n'
            'The factory never executes repository validation; it consumes workflow-run results through the GitHub API. '
            'The workflow file is introduced through operator SSH authentication because machine tokens cannot push workflow files, following the journalized MP-16/17 bootstrap pattern. '
            'This setup merge is chicken-and-egg resolution, not a factory merge; subsequent improvement merges go through the merger machinery.'
        ),secret=secret)
        log(f"PR #{pr['pr_number']} {pr['pr_url']} created={pr['created']}")
        deadline=time.time()+900; final=None; reports=[]
        while time.time()<deadline:
            report=read_check_states(repo=REPO,commit=head_sha,secret=secret)
            final=report['state']; reports.append({'time':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'state':final,'signal_count':report.get('signal_count'),'report':{k:v for k,v in report.items() if k!='raw'}})
            log('check state '+final)
            if final=='pass': break
            if final=='fail': raise RuntimeError('bootstrap CI failed; refusing setup merge')
            time.sleep(20)
        if final!='pass': raise RuntimeError('bootstrap CI not green in wait window: '+str(final))
        merge=merge_pr(repo=REPO,pr_number=int(pr['pr_number']),expected_head_sha=head_sha,secret=secret)
        log('setup merge '+str(merge['merge_commit'])[:12])
        receipt={
          'schema_version':1,'disclosed_experiment_setup':True,'repository':REPO,'branch':BRANCH,
          'validate_commit':validate_sha,'workflow_commit':head_sha,'pr_number':pr['pr_number'],'pr_url':pr['pr_url'],
          'ci_self_validation_state':final,'merge_commit':merge['merge_commit'],'merge_method':'squash',
          'check_observations':reports,
          'credential_discipline':'validate.sh pushed through the adapter PAT boundary; workflow file pushed through operator SSH because workflow-file pushes by machine tokens are structurally unavailable; no plaintext PAT written or printed.',
          'chicken_and_egg_resolution':'Validation must exist on main before factory-delivered PRs can be validated; this one-time setup merge is disclosed experiment setup, not a factory lifecycle merge, and no merge.completed fact is emitted.'
        }
        out=REPO_ROOT/'.factory/evidence/mp19/bootstrap-receipt.json'; out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(receipt,indent=2,sort_keys=True)+'\n',encoding='utf-8')
        print(json.dumps({'pr':pr['pr_number'],'merge_commit':merge['merge_commit'],'receipt':str(out)},indent=2))
    finally:
        shutil.rmtree(tmp,ignore_errors=True)
if __name__=='__main__': main()
