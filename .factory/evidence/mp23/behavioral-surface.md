# Behavioral corpus — human surface

Generated deterministically from `behavioral-facts.jsonl` and `behavioral-chains.json`.
Do not hand-edit; regenerate with `python3 scripts/distill_behavior.py`.

## Chain `059b7a1f-a82…` — 4 job(s)
- Roles: {'builder': 1, 'merger': 1, 'auditor': 2} (complete builder+auditor+merger trio); total actor time 439s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 132 | 10 | 0 | 1 | yes | yes | 3754 |
| auditor | devin | exited | 63 | 9 | 0 | 1 | yes | yes | 3285 |
| builder | devin | exited | 188 | 28 | 0 | 2 | yes | yes | 14848 |
| merger | devin | exited | 56 | 2 | 0 | 1 | yes | no | 977 |

- `auditor` job `df2e1c59-db08-4b52-b2a7-…`: kinds {"execute": 10}; exec verbs {"cat": 2, "cd": 1, "git": 1, "ls": 1, "python3": 1, "sed": 3, "wc": 1}
- `auditor` job `fe95dcdc-0c67-4045-b3e1-…`: kinds {"execute": 9}; exec verbs {"bash": 1, "cat": 3, "find": 1, "ls": 1, "nl": 1, "python3": 1, "sed": 1}
- `builder` job `0d08629a-71c7-4686-8eb2-…`: kinds {"edit": 2, "execute": 25, "read": 1}; exec verbs {"bash": 2, "command": 2, "df": 1, "file": 1, "for": 2, "git": 3, "ls": 2, "mkdir": 2, "node": 4, "python3": 1, "rm": 1, "sed": 3, "whereis": 1}
- `merger` job `0e5e99d2-1a78-454c-b131-…`: kinds {"execute": 2}; exec verbs {"printf": 1, "python3": 1}

## Chain `09eefa35-075…` — 4 job(s)
- Roles: {'builder': 2, 'auditor': 1, 'merger': 1} (complete builder+auditor+merger trio); total actor time 1105s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 64 | 11 | 0 | 1 | yes | yes | 6717 |
| builder | devin | exit-error | 303 | 22 | 0 | 1 | yes | yes | 20985 |
| builder | devin | exited | 693 | 20 | 0 | 1 | yes | yes | 13864 |
| merger | devin | exited | 45 | 2 | 0 | 1 | yes | yes | 801 |

- `auditor` job `b0878997-0338-4935-94a4-…`: kinds {"execute": 11}; exec verbs {"cat": 4, "cd": 1, "find": 1, "head": 1, "nl": 1, "python3": 1, "sed": 1, "which": 1}
- `builder` job `09eefa35-075f-4613-9a7a-…`: kinds {"execute": 22}; exec verbs {"apply_patch": 1, "cat": 7, "command": 1, "git": 4, "ls": 2, "nl": 1, "node": 2, "pwd": 1, "python3": 2, "validate.sh": 1}
- `builder` job `09eefa35-075f-4613-9a7a-…`: kinds {"execute": 20}; exec verbs {"apply_patch": 1, "bash": 1, "cat": 2, "git": 6, "ls": 1, "printf": 1, "python3": 5, "sed": 3}
- `merger` job `f9f689de-0297-43cd-8741-…`: kinds {"execute": 2}; exec verbs {"cat": 1, "ls": 1}

## Chain `0d312e6f-92b…` — 2 job(s)
- Roles: {'auditor': 1, 'builder': 1} (partial chain); total actor time 205s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 43 | 14 | 0 | 1 | yes | yes | 3587 |
| builder | devin | exited | 162 | 8 | 0 | 1 | yes | yes | 4589 |

- `auditor` job `00a8c67e-aff4-4690-b3d3-…`: kinds {"edit": 1, "execute": 7, "read": 6}; exec verbs {"find": 1, "git": 1, "ls": 1, "node": 2, "sed": 1, "wc": 1}
- `builder` job `0d312e6f-92b4-4abc-b5e9-…`: kinds {"execute": 8}; exec verbs {"cat": 1, "command": 1, "for": 1, "git": 2, "ls": 1, "python3": 1, "sed": 1}

## Chain `10f9a3cd-316…` — 3 job(s)
- Roles: {'builder': 3} (partial chain); total actor time 18s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| builder | devin | exited | 6 | 0 | 0 | 0 | no | no | 384 |
| builder | devin | exited | 6 | 0 | 0 | 0 | no | no | 326 |
| builder | devin | exited | 7 | 0 | 0 | 0 | no | no | 287 |

- `builder` job `10f9a3cd-316e-4d7a-9c48-…`: kinds {}; exec verbs {}
- `builder` job `10f9a3cd-316e-4d7a-9c48-…`: kinds {}; exec verbs {}
- `builder` job `10f9a3cd-316e-4d7a-9c48-…`: kinds {}; exec verbs {}

## Chain `11111111-111…` — 2 job(s)
- Roles: {'unknown': 2} (partial chain); total actor time 0s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| unknown | unknown | running | 0 | 0 | 0 | 0 | no | no | 0 |
| unknown | unknown | running | 0 | 0 | 0 | 0 | no | no | 0 |

- `unknown` job `22222222-2222-4222-8222-…`: kinds {}; exec verbs {}
- `unknown` job `33333333-3333-4333-8333-…`: kinds {}; exec verbs {}

## Chain `128cf1d2-6eb…` — 1 job(s)
- Roles: {'unknown': 1} (partial chain); total actor time 6s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| unknown | echo | exited | 6 | 0 | 0 | 0 | no | no | 0 |

- `unknown` job `128cf1d2-6eb6-42df-a815-…`: kinds {}; exec verbs {}

## Chain `27870776-1c7…` — 3 job(s)
- Roles: {'auditor': 1, 'builder': 1, 'merger': 1} (complete builder+auditor+merger trio); total actor time 130s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 29 | 6 | 0 | 1 | yes | yes | 878 |
| builder | pi_acp | exited | 61 | 9 | 0 | 3 | no | no | 4975 |
| merger | devin | exited | 40 | 6 | 0 | 1 | yes | yes | 1009 |

- `auditor` job `09073cc4-1a5a-4e51-9701-…`: kinds {"execute": 6}; exec verbs {"cat": 1, "cd": 1, "ls": 1, "python3": 1, "sed": 1, "wc": 1}
- `builder` job `27870776-1c76-47ad-ad74-…`: kinds {"edit": 2, "execute": 4, "read": 3}; exec verbs {}
- `merger` job `93cb7eb6-25a0-4409-be5e-…`: kinds {"execute": 6}; exec verbs {"cat": 4, "find": 1, "ls": 1}

## Chain `2f9af003-6bb…` — 7 job(s)
- Roles: {'builder': 6, 'auditor': 1} (partial chain); total actor time 321s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 116 | 9 | 0 | 1 | yes | yes | 3931 |
| builder | devin | exited | 12 | 4 | 0 | 1 | yes | yes | 1515 |
| builder | devin | exit-error | 38 | 6 | 0 | 1 | yes | yes | 1642 |
| builder | devin | exited | 32 | 3 | 0 | 1 | yes | yes | 1241 |
| builder | devin | exited | 25 | 3 | 0 | 1 | yes | yes | 1594 |
| builder | devin | exited | 55 | 6 | 0 | 1 | yes | yes | 1876 |
| builder | devin | exited | 43 | 5 | 0 | 1 | yes | yes | 1195 |

- `auditor` job `c6fc40b8-8cbf-44a7-949f-…`: kinds {"execute": 9}; exec verbs {"cat": 2, "find": 2, "git": 2, "printf": 1, "python3": 1, "set": 1}
- `builder` job `2f9af003-6bb9-4589-905e-…`: kinds {"execute": 4}; exec verbs {"cat": 1, "git": 1, "ls": 1, "mkdir": 1}
- `builder` job `2f9af003-6bb9-4589-905e-…`: kinds {"execute": 6}; exec verbs {"cd": 1, "git": 3, "ls": 1, "mkdir": 1}
- `builder` job `2f9af003-6bb9-4589-905e-…`: kinds {"execute": 3}; exec verbs {"ls": 1, "mkdir": 1, "printf": 1}
- `builder` job `c1385fde-a71d-4056-8369-…`: kinds {"execute": 3}; exec verbs {"git": 2, "sed": 1}
- `builder` job `c1385fde-a71d-4056-8369-…`: kinds {"execute": 6}; exec verbs {"cat": 1, "git": 3, "python3": 2}
- `builder` job `c1385fde-a71d-4056-8369-…`: kinds {"execute": 5}; exec verbs {"git": 4, "python3": 1}

## Chain `31aeb9d1-c96…` — 3 job(s)
- Roles: {'unknown': 3} (partial chain); total actor time 15s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| unknown | echo | exit-error | 5 | 0 | 0 | 0 | no | no | 0 |
| unknown | echo | exit-error | 5 | 0 | 0 | 0 | no | no | 0 |
| unknown | echo | exit-error | 5 | 0 | 0 | 0 | no | no | 0 |

- `unknown` job `31aeb9d1-c965-4f9e-81d3-…`: kinds {}; exec verbs {}
- `unknown` job `31aeb9d1-c965-4f9e-81d3-…`: kinds {}; exec verbs {}
- `unknown` job `31aeb9d1-c965-4f9e-81d3-…`: kinds {}; exec verbs {}

## Chain `345f02c1-ad8…` — 1 job(s)
- Roles: {'unknown': 1} (partial chain); total actor time 6s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| unknown | echo | exited | 6 | 0 | 0 | 0 | no | no | 0 |

- `unknown` job `345f02c1-ad8f-494d-88e6-…`: kinds {}; exec verbs {}

## Chain `435ced29-fa5…` — 2 job(s)
- Roles: {'builder': 2} (partial chain); total actor time 110s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| builder | devin | exited | 69 | 7 | 0 | 2 | yes | no | 3417 |
| builder | devin | exited | 40 | 2 | 0 | 2 | no | no | 1541 |

- `builder` job `435ced29-fa53-4477-9d67-…`: kinds {"execute": 4, "read": 1, "unspecified": 2}; exec verbs {"git": 2, "ls": 1, "printf": 1}
- `builder` job `435ced29-fa53-4477-9d67-…`: kinds {"unspecified": 2}; exec verbs {}

## Chain `4abba643-453…` — 3 job(s)
- Roles: {'merger': 1, 'builder': 1, 'auditor': 1} (complete builder+auditor+merger trio); total actor time 643s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 247 | 25 | 0 | 1 | yes | yes | 10893 |
| builder | devin | exited | 327 | 30 | 0 | 1 | yes | yes | 12283 |
| merger | devin | exited | 69 | 4 | 0 | 1 | yes | no | 3628 |

- `auditor` job `a8419867-78e8-498b-a0e2-…`: kinds {"execute": 25}; exec verbs {"apt-cache": 2, "cat": 6, "cd": 1, "command": 1, "dpkg-query": 1, "find": 1, "git": 1, "grep": 2, "ls": 2, "node": 1, "python3": 1, "rm": 3, "sed": 1, "set": 2}
- `builder` job `4abba643-453d-4b83-a989-…`: kinds {"execute": 30}; exec verbs {"-d": 1, "apt-cache": 1, "bash": 1, "cat": 1, "cp": 1, "df": 1, "git": 5, "grep": 3, "mkdir": 1, "printf": 4, "python": 2, "python3": 3, "rm": 3, "sed": 1, "validate.sh": 2}
- `merger` job `49f1b6e8-c665-475d-b2be-…`: kinds {"execute": 4}; exec verbs {"echo": 1, "grep": 1, "pwd": 1, "python3": 1}

## Chain `4f3ef4fe-2b6…` — 1 job(s)
- Roles: {'auditor': 1} (partial chain); total actor time 139s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exit-error | 139 | 9 | 0 | 1 | yes | no | 5701 |

- `auditor` job `4f3ef4fe-2b69-46c9-9a0a-…`: kinds {"execute": 9}; exec verbs {"cat": 1, "git": 2, "ls": 1, "node": 1, "python3": 1, "sed": 2, "wc": 1}

## Chain `5eca05cd-9af…` — 2 job(s)
- Roles: {'auditor': 1, 'builder': 1} (partial chain); total actor time 1372s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 184 | 29 | 0 | 1 | yes | yes | 10995 |
| builder | devin | exited | 1188 | 49 | 0 | 1 | yes | yes | 27876 |

- `auditor` job `27aa6fb1-6a45-46d2-943c-…`: kinds {"execute": 29}; exec verbs {"bash": 2, "cat": 6, "command": 1, "curl": 1, "df": 1, "find": 3, "git": 2, "grep": 3, "ls": 2, "python3": 1, "rm": 2, "sed": 4, "wc": 1}
- `builder` job `5eca05cd-9af2-4271-a397-…`: kinds {"execute": 48, "unspecified": 1}; exec verbs {"apt-cache": 1, "apt-get": 1, "bash": 2, "cat": 7, "curl": 3, "find": 3, "for": 1, "git": 6, "grep": 5, "id": 1, "ls": 4, "python": 1, "python3": 6, "sed": 5, "which": 2}

## Chain `66903468-ef0…` — 4 job(s)
- Roles: {'merger': 1, 'auditor': 2, 'builder': 1} (complete builder+auditor+merger trio); total actor time 140s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 18 | 7 | 0 | 1 | yes | yes | 896 |
| auditor | devin | exited | 24 | 7 | 0 | 1 | yes | yes | 1160 |
| builder | devin | exited | 75 | 14 | 0 | 1 | yes | yes | 5207 |
| merger | devin | exited | 22 | 2 | 0 | 1 | yes | no | 809 |

- `auditor` job `643f81e5-b31d-42ea-b182-…`: kinds {"execute": 7}; exec verbs {"cat": 2, "git": 1, "ls": 1, "sed": 1, "validate.sh": 1, "wc": 1}
- `auditor` job `6e73dabe-2fc8-4ece-bec3-…`: kinds {"edit": 1, "execute": 6}; exec verbs {"cat": 1, "git": 1, "ls": 1, "printf": 1, "validate.sh": 1, "wc": 1}
- `builder` job `cc70eefd-2178-4cf1-9a95-…`: kinds {"execute": 14}; exec verbs {"bash": 2, "command": 1, "git": 7, "ls": 1, "printf": 1, "python3": 1, "sed": 1}
- `merger` job `32072129-6d18-48ff-aa56-…`: kinds {"edit": 1, "execute": 1}; exec verbs {"ls": 1}

## Chain `6defe2d3-d2a…` — 2 job(s)
- Roles: {'auditor': 1, 'builder': 1} (partial chain); total actor time 178s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 83 | 12 | 0 | 1 | yes | no | 6279 |
| builder | devin | exited | 95 | 13 | 0 | 1 | yes | yes | 11473 |

- `auditor` job `4f3ef4fe-2b69-46c9-9a0a-…`: kinds {"execute": 12}; exec verbs {"cat": 4, "git": 1, "ls": 1, "nl": 1, "node": 2, "sed": 1, "wc": 1, "which": 1}
- `builder` job `6defe2d3-d2a9-4515-b086-…`: kinds {"execute": 12, "search": 1}; exec verbs {"command": 2, "for": 1, "git": 6, "ls": 1, "node": 1, "python3": 1}

## Chain `7392b3b6-262…` — 3 job(s)
- Roles: {'merger': 3} (partial chain); total actor time 69s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| merger | devin | exited | 27 | 5 | 0 | 1 | yes | no | 957 |
| merger | devin | exited | 21 | 3 | 0 | 1 | yes | no | 1008 |
| merger | devin | exited | 21 | 6 | 0 | 1 | yes | no | 1400 |

- `merger` job `7392b3b6-262a-48d7-99c1-…`: kinds {"execute": 5}; exec verbs {"cat": 3, "sed": 1, "wc": 1}
- `merger` job `7392b3b6-262a-48d7-99c1-…`: kinds {"execute": 3}; exec verbs {"cat": 1, "ls": 1, "sed": 1}
- `merger` job `7392b3b6-262a-48d7-99c1-…`: kinds {"execute": 6}; exec verbs {"cat": 1, "ls": 2, "python3": 1, "sed": 2}

## Chain `7ae22bce-8ce…` — 4 job(s)
- Roles: {'auditor': 2, 'merger': 1, 'builder': 1} (complete builder+auditor+merger trio); total actor time 481s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 54 | 6 | 0 | 1 | yes | yes | 4045 |
| auditor | devin | exited | 106 | 10 | 0 | 1 | yes | yes | 4897 |
| builder | devin | exited | 286 | 22 | 0 | 1 | yes | yes | 12886 |
| merger | devin | exited | 35 | 5 | 0 | 1 | yes | no | 1215 |

- `auditor` job `142123cc-0f07-46b5-8e07-…`: kinds {"execute": 6}; exec verbs {"cat": 1, "cd": 2, "command": 1, "printf": 2}
- `auditor` job `142123cc-0f07-46b5-8e07-…`: kinds {"edit": 1, "execute": 7, "read": 2}; exec verbs {"git": 1, "ls": 1, "node": 3, "sed": 1, "which": 1}
- `builder` job `7ae22bce-8ce7-43f5-82af-…`: kinds {"execute": 22}; exec verbs {"cat": 6, "command": 2, "git": 9, "ls": 1, "python3": 3, "validate.sh": 1}
- `merger` job `7392b3b6-262a-48d7-99c1-…`: kinds {"edit": 1, "execute": 2, "read": 2}; exec verbs {"grep": 1, "wc": 1}

## Chain `83f3763b-d90…` — 3 job(s)
- Roles: {'merger': 3} (partial chain); total actor time 89s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| merger | devin | exited | 21 | 5 | 0 | 1 | yes | no | 952 |
| merger | devin | exited | 46 | 3 | 0 | 1 | yes | no | 945 |
| merger | devin | exited | 22 | 4 | 0 | 1 | yes | no | 1248 |

- `merger` job `83f3763b-d903-4a49-bc95-…`: kinds {"edit": 1, "execute": 4}; exec verbs {"cat": 1, "sed": 2, "wc": 1}
- `merger` job `83f3763b-d903-4a49-bc95-…`: kinds {"execute": 3}; exec verbs {"cat": 1, "printf": 1, "sed": 1}
- `merger` job `83f3763b-d903-4a49-bc95-…`: kinds {"execute": 4}; exec verbs {"cat": 1, "printf": 2, "wc": 1}

## Chain `845aa945-1d0…` — 2 job(s)
- Roles: {'builder': 1, 'auditor': 1} (partial chain); total actor time 495s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 89 | 8 | 0 | 1 | yes | no | 5973 |
| builder | devin | exited | 406 | 21 | 0 | 1 | yes | yes | 27749 |

- `auditor` job `94f3502e-48a9-4cf7-b5a2-…`: kinds {"edit": 1, "execute": 5, "read": 2}; exec verbs {"cat": 1, "ls": 1, "node": 3}
- `builder` job `845aa945-1d00-4ad6-935b-…`: kinds {"execute": 17, "read": 4}; exec verbs {"cat": 2, "command": 2, "for": 3, "git": 4, "ls": 1, "printf": 1, "python3": 3, "sed": 1}

## Chain `8d187682-0ae…` — 4 job(s)
- Roles: {'auditor': 2, 'builder': 1, 'merger': 1} (complete builder+auditor+merger trio); total actor time 346s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 27 | 7 | 0 | 1 | yes | yes | 1059 |
| auditor | devin | exited | 45 | 8 | 0 | 1 | yes | yes | 2067 |
| builder | devin | exited | 228 | 20 | 0 | 1 | yes | yes | 10579 |
| merger | devin | exited | 46 | 9 | 0 | 1 | yes | no | 2247 |

- `auditor` job `0e461653-eeda-400f-9202-…`: kinds {"execute": 5, "read": 2}; exec verbs {"cat": 1, "ls": 1, "node": 1, "printf": 1, "python3": 1}
- `auditor` job `93c83da5-2d53-424a-94e6-…`: kinds {"execute": 8}; exec verbs {"cat": 4, "ls": 1, "node": 2, "validate.sh": 1}
- `builder` job `1766399f-553b-4d2a-b0f4-…`: kinds {"execute": 20}; exec verbs {"apt-cache": 1, "cat": 1, "command": 1, "find": 1, "for": 1, "git": 5, "ls": 1, "printf": 5, "python3": 2, "set": 2}
- `merger` job `f143aa4b-37be-434e-aeac-…`: kinds {"execute": 9}; exec verbs {"cat": 1, "cd": 1, "find": 1, "ls": 1, "sed": 5}

## Chain `92ec4125-656…` — 3 job(s)
- Roles: {'auditor': 1, 'builder': 1, 'merger': 1} (complete builder+auditor+merger trio); total actor time 318s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 39 | 10 | 0 | 1 | yes | yes | 3468 |
| builder | devin | exited | 259 | 33 | 0 | 1 | yes | yes | 17716 |
| merger | devin | exited | 20 | 3 | 0 | 1 | yes | yes | 1129 |

- `auditor` job `2a49a810-4135-4fdd-899b-…`: kinds {"edit": 1, "execute": 9}; exec verbs {"cat": 2, "command": 1, "ls": 1, "node": 1, "sed": 2, "validate.sh": 1, "wc": 1}
- `builder` job `92ec4125-656c-4158-8155-…`: kinds {"execute": 33}; exec verbs {"bash": 1, "cat": 8, "command": 1, "curl": 1, "df": 1, "git": 8, "ls": 2, "printf": 1, "python3": 4, "rm": 1, "sed": 1, "set": 3, "whereis": 1}
- `merger` job `c59136cb-3224-4f43-96ed-…`: kinds {"execute": 3}; exec verbs {"cat": 1, "ls": 1, "printf": 1}

## Chain `b0878997-033…` — 1 job(s)
- Roles: {'auditor': 1} (partial chain); total actor time 157s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exit-error | 157 | 10 | 0 | 1 | yes | yes | 5644 |

- `auditor` job `b0878997-0338-4935-94a4-…`: kinds {"execute": 10}; exec verbs {"cat": 4, "command": 1, "ls": 1, "node": 1, "sed": 1, "validate.sh": 1, "wc": 1}

## Chain `b1dd8bf8-d4c…` — 4 job(s)
- Roles: {'unknown': 4} (partial chain); total actor time 22s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| unknown | echo | exited | 5 | 0 | 0 | 0 | no | no | 0 |
| unknown | echo | exited | 6 | 0 | 0 | 0 | no | no | 0 |
| unknown | echo | exited | 6 | 0 | 0 | 0 | no | no | 0 |
| unknown | echo | exited | 5 | 0 | 0 | 0 | no | no | 0 |

- `unknown` job `b1dd8bf8-d4c7-439c-9b92-…`: kinds {}; exec verbs {}
- `unknown` job `b1dd8bf8-d4c7-439c-9b92-…`: kinds {}; exec verbs {}
- `unknown` job `b1dd8bf8-d4c7-439c-9b92-…`: kinds {}; exec verbs {}
- `unknown` job `b1dd8bf8-d4c7-439c-9b92-…`: kinds {}; exec verbs {}

## Chain `b7c0aab5-da7…` — 3 job(s)
- Roles: {'auditor': 1, 'builder': 1, 'merger': 1} (complete builder+auditor+merger trio); total actor time 200s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 97 | 8 | 0 | 1 | yes | yes | 2988 |
| builder | opencode | exited | 53 | 17 | 0 | 6 | no | no | 0 |
| merger | devin | exited | 50 | 4 | 0 | 1 | yes | yes | 2519 |

- `auditor` job `9542fd89-51de-4812-987e-…`: kinds {"execute": 8}; exec verbs {"cat": 1, "git": 2, "ls": 1, "python3": 1, "sed": 1, "set": 1, "wc": 1}
- `builder` job `b7c0aab5-da78-48c4-8224-…`: kinds {"edit": 2, "execute": 9, "read": 5, "search": 1}; exec verbs {}
- `merger` job `fe62c264-16fb-4711-a1ea-…`: kinds {"execute": 4}; exec verbs {"cat": 1, "printf": 2, "sed": 1}

## Chain `b88376a0-f4d…` — 5 job(s)
- Roles: {'builder': 2, 'auditor': 3} (partial chain); total actor time 638s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 123 | 10 | 0 | 1 | yes | no | 4481 |
| auditor | devin | exited | 100 | 17 | 0 | 1 | yes | no | 8475 |
| auditor | devin | exited | 35 | 8 | 0 | 1 | yes | yes | 2045 |
| builder | devin | exited | 43 | 9 | 0 | 1 | yes | yes | 2848 |
| builder | devin | exited | 337 | 22 | 0 | 1 | yes | yes | 15946 |

- `auditor` job `27522599-1500-41a9-a276-…`: kinds {"execute": 10}; exec verbs {"find": 1, "git": 1, "ls": 1, "node": 1, "printf": 2, "python3": 2, "sed": 2}
- `auditor` job `7f3e284a-196a-4390-9189-…`: kinds {"edit": 1, "execute": 16}; exec verbs {"git": 4, "ls": 1, "node": 4, "sed": 5, "wc": 1, "which": 1}
- `auditor` job `d2307d10-2755-4ed3-a576-…`: kinds {"edit": 1, "execute": 3, "read": 2, "search": 2}; exec verbs {"ls": 2, "rg": 1}
- `builder` job `2302999d-3cc3-41ec-8ca9-…`: kinds {"execute": 9}; exec verbs {"for": 1, "git": 2, "ls": 1, "node": 1, "python3": 2, "sed": 2}
- `builder` job `b88376a0-f4d6-424d-9c3c-…`: kinds {"execute": 21, "unspecified": 1}; exec verbs {"cat": 1, "compgen": 1, "for": 1, "git": 8, "ls": 1, "node": 1, "python3": 4, "set": 2, "which": 2}

## Chain `c0b79143-b48…` — 1 job(s)
- Roles: {'unknown': 1} (partial chain); total actor time 6s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| unknown | echo | exited | 6 | 0 | 0 | 0 | no | no | 0 |

- `unknown` job `c0b79143-b48e-4d15-9611-…`: kinds {}; exec verbs {}

## Chain `cc70eefd-217…` — 1 job(s)
- Roles: {'merger': 1} (partial chain); total actor time 13s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| merger | devin | exited | 13 | 3 | 0 | 1 | yes | no | 439 |

- `merger` job `cc70eefd-2178-4cf1-9a95-…`: kinds {"execute": 3}; exec verbs {"printf": 2, "python3": 1}

## Chain `ce122522-572…` — 2 job(s)
- Roles: {'auditor': 1, 'builder': 1} (partial chain); total actor time 467s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 124 | 17 | 0 | 1 | yes | yes | 8136 |
| builder | devin | exited | 343 | 25 | 0 | 1 | yes | yes | 19355 |

- `auditor` job `941a7f9a-4228-4ebb-89a6-…`: kinds {"execute": 17}; exec verbs {"cat": 3, "file": 1, "git": 2, "grep": 1, "ls": 1, "nl": 1, "node": 1, "printf": 2, "python3": 1, "sed": 1, "validate.sh": 1, "wc": 1, "which": 1}
- `builder` job `ce122522-5720-46f2-81e9-…`: kinds {"execute": 24, "read": 1}; exec verbs {"cat": 4, "command": 1, "for": 2, "git": 5, "ls": 2, "mkdir": 1, "nl": 2, "node": 1, "python3": 4, "sed": 1, "validate.sh": 1}

## Chain `d4ef2aab-32e…` — 2 job(s)
- Roles: {'auditor': 1, 'builder': 1} (partial chain); total actor time 413s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 60 | 11 | 0 | 1 | yes | yes | 4149 |
| builder | devin | exited | 353 | 45 | 0 | 4 | yes | yes | 29828 |

- `auditor` job `73818470-e417-413c-bedc-…`: kinds {"execute": 11}; exec verbs {"cat": 4, "git": 3, "nl": 2, "node": 1, "which": 1}
- `builder` job `d4ef2aab-32ee-485c-bbd2-…`: kinds {"edit": 11, "execute": 29, "read": 5}; exec verbs {"cat": 1, "cd": 6, "command": 1, "fd": 1, "file": 1, "for": 3, "git": 9, "ldconfig": 1, "ls": 1, "printf": 1, "python3": 4}

## Chain `da621f0f-390…` — 1 job(s)
- Roles: {'merger': 1} (partial chain); total actor time 26s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| merger | devin | exited | 26 | 6 | 0 | 1 | yes | no | 908 |

- `merger` job `da621f0f-390b-4c01-a859-…`: kinds {"edit": 1, "execute": 5}; exec verbs {"cat": 2, "git": 1, "ls": 1, "python3": 1}

## Chain `daa62e07-7db…` — 3 job(s)
- Roles: {'auditor': 1, 'merger': 1, 'builder': 1} (complete builder+auditor+merger trio); total actor time 115s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 46 | 9 | 0 | 1 | yes | yes | 2667 |
| builder | agy | exited | 52 | 9 | 0 | 2 | yes | yes | 1759 |
| merger | devin | exited | 17 | 4 | 0 | 1 | yes | yes | 811 |

- `auditor` job `70a90ccd-a8e5-4a0f-840e-…`: kinds {"execute": 9}; exec verbs {"cat": 2, "git": 1, "ls": 1, "node": 1, "python3": 1, "sed": 2, "validate.sh": 1}
- `builder` job `daa62e07-7dbd-4905-b13f-…`: kinds {"edit": 2, "execute": 4, "read": 3}; exec verbs {}
- `merger` job `b0280bc4-75ef-41a9-a9ec-…`: kinds {"execute": 4}; exec verbs {"cat": 2, "python3": 1, "wc": 1}

## Chain `e86f4ad3-734…` — 3 job(s)
- Roles: {'merger': 1, 'auditor': 1, 'builder': 1} (complete builder+auditor+merger trio); total actor time 638s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 93 | 12 | 0 | 1 | yes | yes | 7158 |
| builder | devin | exited | 524 | 27 | 0 | 1 | yes | yes | 18137 |
| merger | devin | exited | 21 | 3 | 0 | 1 | yes | yes | 921 |

- `auditor` job `5a93913e-2889-4bd8-a7d2-…`: kinds {"edit": 1, "execute": 11}; exec verbs {"cat": 5, "cd": 2, "ls": 1, "sed": 1, "wc": 1, "which": 1}
- `builder` job `e86f4ad3-734c-4ff6-9cdf-…`: kinds {"execute": 27}; exec verbs {"cat": 5, "cd": 2, "command": 2, "git": 10, "ls": 1, "nl": 2, "python3": 5}
- `merger` job `248847e8-570c-40c7-a120-…`: kinds {"execute": 3}; exec verbs {"cat": 1, "printf": 1, "python3": 1}

## Chain `e9a49e3e-a85…` — 3 job(s)
- Roles: {'unknown': 3} (partial chain); total actor time 26s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| unknown | echo | timeout | 9 | 0 | 0 | 0 | no | no | 0 |
| unknown | echo | timeout | 9 | 0 | 0 | 0 | no | no | 0 |
| unknown | echo | timeout | 9 | 0 | 0 | 0 | no | no | 0 |

- `unknown` job `e9a49e3e-a855-4812-a3a2-…`: kinds {}; exec verbs {}
- `unknown` job `e9a49e3e-a855-4812-a3a2-…`: kinds {}; exec verbs {}
- `unknown` job `e9a49e3e-a855-4812-a3a2-…`: kinds {}; exec verbs {}

## Chain `efa3bcf0-a2d…` — 1 job(s)
- Roles: {'merger': 1} (partial chain); total actor time 26s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| merger | devin | exited | 26 | 7 | 0 | 1 | yes | yes | 1945 |

- `merger` job `efa3bcf0-a2d5-4177-a533-…`: kinds {"execute": 7}; exec verbs {"cat": 1, "git": 1, "ls": 1, "python3": 2, "sed": 1, "wc": 1}

## Chain `ff6de4a2-20c…` — 2 job(s)
- Roles: {'auditor': 1, 'builder': 1} (partial chain); total actor time 183s

| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| auditor | devin | exited | 84 | 13 | 0 | 1 | yes | no | 7895 |
| builder | devin | exited | 99 | 12 | 0 | 1 | yes | yes | 10079 |

- `auditor` job `8b18f548-93ae-42ec-9bb9-…`: kinds {"edit": 1, "execute": 12}; exec verbs {"cat": 2, "git": 2, "ls": 1, "node": 2, "python3": 1, "sed": 2, "wc": 1, "which": 1}
- `builder` job `ff6de4a2-20cc-4e4b-9023-…`: kinds {"execute": 12}; exec verbs {"cat": 1, "command": 2, "git": 5, "ls": 2, "node": 1, "python3": 1}

