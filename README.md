# Foldline

**Code Olympics Winter Championship 2026 — Precision discipline**

A timezone converter that refuses to guess. Most datetime libraries
silently "resolve" two kinds of local times:

- **Gap times** never occur, because clocks jump forward
  (`2026-03-08 02:30` in `America/New_York`).
- **Fold times** occur twice, because clocks fall back
  (`2026-11-01 01:30` in `America/New_York` is both `-04:00` and `-05:00`).

Python's `zoneinfo` attaches an offset to both without telling you, which
is how scheduling bugs are born. Foldline detects gap/fold/normal by
round-tripping through UTC, explains exactly what you handed it, and
only converts when the answer is unambiguous — or when you explicitly
pick a side. Wrong input fails loudly with a specific reason and a
distinct exit code; nothing is ever silently repaired.

## Try it in your browser / 网页版

No install needed: **[12linli.github.io/foldline](https://12linli.github.io/foldline/)**
is a free, bilingual (中文/English), mobile-friendly checker for
everyone — pick a city and a time and see whether that time exists,
happens twice, what it is in other cities, and when the clocks next
change. It is a single static file ([`docs/index.html`](docs/index.html),
browser `Intl` time zone data, no tracking, nothing leaves your
device) using the same round-trip detection as the library below.
Try the built-in examples: `2026-03-08 02:30` in New York never
happens; `2026-11-01 01:30` in New York happens twice.

## Install

Python 3.9+, standard library only. From a checkout (no install step),
or as a package:

```bash
git clone https://github.com/12Linli/foldline && cd foldline
python3 foldline.py --version        # foldline 0.3.0
pip install .                        # provides the `foldline` command
```

Not yet on PyPI. As a library: `from foldline import classify, resolve,
verify_time, verify_batch, next_transition`.

## Run it

```bash
python3 foldline.py classify "2026-11-01 01:30" America/New_York
# 2026-11-01 01:30 in America/New_York: fold
#   2026-11-01 01:30:00 -04:00 (EDT) = 2026-11-01 05:30:00 UTC
#   2026-11-01 01:30:00 -05:00 (EST) = 2026-11-01 06:30:00 UTC

python3 foldline.py convert "2026-11-01 01:30" America/New_York --to Asia/Shanghai
# refused (fold): ... occurs twice ... Re-run with --fold earlier|later|both.  (exit 3)

python3 foldline.py convert "2026-11-01 01:30" America/New_York --to Asia/Shanghai --fold both
python3 foldline.py convert "2026-03-08 02:30" America/New_York --to UTC --gap shift
# shifts forward past the gap, preserving minutes-into-the-gap: 03:30 -04:00

python3 foldline.py add "2026-03-08 00:30" America/New_York PT2H --mode absolute
# 03:30 -04:00, plus a note that wall-clock addition would land in the gap

python3 foldline.py next-transition "2026-01-01 00:00" America/New_York
# next transition in America/New_York: 2026-03-08 07:00:00 UTC (-05:00 -> -04:00, clocks jump forward (gap))

python3 foldline.py batch examples/batch.json
# #0 ok (normal): 2026-06-15 12:00:00 -04:00 America/New_York -> 2026-06-16 00:00:00 +08:00 Asia/Shanghai
# #1 ok (fold): 2026-11-01 01:30:00 -04:00 America/New_York -> ... (+1 more)
# #2 ok (gap): 2026-03-08 03:30:00 -04:00 America/New_York -> ...
# #3 ok (normal): 2026-06-15 12:00:00 +05:45 Asia/Kathmandu -> 2026-06-15 06:15:00 +00:00 UTC
# summary: 4/4 ok, 0 refused, 0 error

python3 foldline.py schema            # print the JSON Schemas (see below)
```

Every command accepts `--json`. Exit codes: `0` ok, `2` bad input,
`3` gap/fold refused.

**Batch verification** (`batch`, new in 0.3.0) checks many wall-clock
times in one call. Input is a JSON file — or stdin with `-` — holding
either an array of items or `{"items": [...], "to_zone": ..., "fold":
..., "gap": ...}` defaults; `--to`/`--fold`/`--gap` flags override the
file, and a per-item value overrides both. Each item is judged
independently and reported in place (`index`, echoed `input`,
`result`), so one ambiguous or malformed entry never stops the rest:
the payload is `{status: ok|partial|failed, summary: {total, ok,
refused, error}, results: [...]}`. Exit code is `0` when every item
verifies, `2` when any item is bad input, otherwise `3` when any item
is a refused gap/fold — the full result prints either way. Batches are
capped at 1000 items (`MAX_BATCH_SIZE`); a max-size batch verifies in
~0.1s.

## Run the tests

```bash
python3 -m unittest discover -s tests -v
```

58 tests, all against real IANA tzdb transitions: US/EU one-hour jumps
with exact boundary seconds, Lord Howe's 30-minute DST, Sydney's
reversed seasons, Samoa's skipped day (2011-12-30), Kathmandu `+05:45`,
Chatham `+13:45`, and a hostile-input battery (impossible dates, leap
seconds, offsets posing as wall clocks, full-width digits, injection
strings, year/month durations whose length is undefined), plus batch
semantics (order, overrides, exit-code precedence, size cap), JSON
Schema export consistency, calendar/duration boundaries (1900 vs 2000
leap years, years 0001/9999, the exact `timedelta` ceiling) and a
max-size-batch performance guard.

## Design decisions

- **Refuse by default.** `--fold`/`--gap` policies are opt-in; the
  default answer to an ambiguous question is an explanation, not a coin
  flip. This is the whole point of the tool.
- **Detection by round-trip, not by transition tables.** A candidate
  instant is real iff local → UTC → local reproduces the same wall time
  and offset. That stays correct for 30-minute shifts, date-line skips
  and historical oddities without special cases.
- **Wall vs absolute addition are different operations.** `add --mode
  wall` moves the clock reading (calendar semantics); `--mode absolute`
  moves elapsed time. When they disagree, Foldline prints both instead
  of hiding the difference.
- **Strict parsers.** Wall clocks must be exactly
  `YYYY-MM-DD HH:MM[:SS]`; durations are ISO-8601 without years/months
  (their length depends on the start date, so accepting them would be
  another silent guess). Fixed offsets like `+08:00` are rejected as
  zones because they carry no DST rules.
- **Standard library only**, so a judge can run it from a clean checkout
  with zero setup.

## AI use

Built with an AI coding assistant (Muse) during the competition window:
the assistant wrote the code and tests from the author's brief, and the
author reviewed the gap/fold semantics, the refusal-by-default policy
and the test cases. All code was written inside the 18–21 Dec 2026
window; commit history shows the build.

## Changelog

See [CHANGELOG.md](CHANGELOG.md). Current version: 0.3.0.

## License

MIT

## Agent tool API

`verify_time()` in `foldline.py` is a deterministic structured
interface for agent/tool callers (schema: `TOOL_SCHEMA`, example:
`examples/agent_tool.py`). Gap/fold inputs return `status: "refused"`
with both candidates instead of a guess, so the calling agent asks
the user which instant they meant. Offsets are reported exactly,
including historical offset seconds (e.g. `+00:19:32`), and
microseconds are preserved end to end.

`verify_batch(items, to_zone=..., fold=..., gap=...)` is the same
contract for many times at once (schema: `BATCH_TOOL_SCHEMA`), with
per-item overrides and a `{total, ok, refused, error}` summary. All
input/output shapes are published as JSON Schema (draft 2020-12) in
[`schemas/foldline.schema.json`](schemas/foldline.schema.json) —
`$defs` for `verify_input`, `verify_result`, `batch_input`,
`batch_result` and the `describe` record. `export_schemas()` in code
is the source of truth; `foldline schema [-o PATH]` prints or writes
the document, and a test keeps the checked-in file identical to it.
