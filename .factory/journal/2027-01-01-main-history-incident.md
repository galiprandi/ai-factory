
## 23:59Z — RESOLVED: main restored, protection enabled, pitch re-registered

- Restoration method: `git merge --no-ff 0d53eea` onto current main (cherry-pick abandoned: wrong tool, its 3-way base cb629a9 already contained the content producing phantom DU conflicts). The merge applied 100% clean — all MP-30 paths were pure adds.
- Validation before push: 748 tests green (645 pre-incident + 103 provisioner tests) in the restored tree, PYTHON pointed at the workspace venv (fresh clone lacks one — first validate run's 46 "errors" were environmental ImportErrors, not breakage; journalized so nobody panics at that log).
- Push: fast-forward 62d683c..42bc956, no force. Branch protection now active on main: force-pushes and deletion BLOCKED at GitHub level — the incident is now technically impossible to repeat.
- Packaging-fix pitch re-registered (previous chain ended terminal not-buildable — correctly, since its base assumption was false at the time).
- Lesson for the operating manual: never resolve divergent main with rebase+push of local commits while merges are landing; if a push is rejected non-fast-forward, STOP — never force. The protection rule now enforces this mechanically.
