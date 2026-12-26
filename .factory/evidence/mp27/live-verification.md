# MP-27 live verification evidence

- Date (UTC): 2026-12-26T01:19:56Z
- Deploy run: https://github.com/galiprandi/sudoku/actions/runs/51876531768 — completed success

## HTTP status checks
```
https://galiprandi.github.io/sudoku/ -> 200
https://galiprandi.github.io/sudoku/manifest.json -> 200
https://galiprandi.github.io/sudoku/service-worker.js -> 200
https://galiprandi.github.io/sudoku/icons/icon-192.png -> 200
https://galiprandi.github.io/sudoku/app.js -> 200
https://galiprandi.github.io/sudoku/style.css -> 200
https://galiprandi.github.io/sudoku/puzzle.js -> 200
https://galiprandi.github.io/sudoku/index.html -> 200
```

## Response headers (index)
```
HTTP/2 200 
server: GitHub.com
content-type: text/html; charset=utf-8
last-modified: Sat, 26 Dec 2026 01:19:16 GMT
access-control-allow-origin: *
strict-transport-security: max-age=31556952
etag: "6b2f1614-76b"
expires: Sat, 26 Dec 2026 01:29:56 GMT
cache-control: max-age=600
x-proxy-cache: MISS
x-github-request-id: 1F96:225933:A0F903:B2A00F:6B2F1638
x-github-edge-region: brazilsouth
```

## Game content markers in served HTML
```
id="board" class="sudoku-board"
mistake-counter
notes-toggle
rel="manifest"
service-worker.js
Sudoku board
```

## manifest.json served content
```
{
  "name": "Sudoku",
  "short_name": "Sudoku",
  "start_url": "./",
  "scope": "./",
  "display": "standalone",
  "background_color": "#eef2f7",
  "theme_color": "#1a73e8",
```

## Negative control: dev tooling NOT deployed
```
validate.sh -> 404
verify.js -> 404
mp25_intake_proof_20261224210827z3b23ca3a.md -> 404
README.md -> 404
```
