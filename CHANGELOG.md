# Changelog

## 0.3.0 — 2026-12-27

- Batch verification: `verify_batch()` API and `foldline batch`
  command verify up to 1000 wall-clock times in one structured call.
  Input is a JSON array of items or an object with batch-wide
  `to_zone`/`fold`/`gap` defaults (file, or stdin); per-item values
  override defaults. Every item is judged independently and reported
  in place with its index and echoed input, under a
  `{status: ok|partial|failed, summary: {total, ok, refused, error}}`
  envelope — one refused or malformed item never stops the batch.
  CLI exit codes: 0 all ok, 2 any bad input, otherwise 3 any refused.
- JSON Schema export: `export_schemas()` + `foldline schema [-o PATH]`
  publish draft-2020-12 schemas for the verify/batch inputs and
  results; the generated document is checked in at
  `schemas/foldline.schema.json` and a test keeps it identical to the
  code. `BATCH_TOOL_SCHEMA` joins `TOOL_SCHEMA` for agent callers.
- Boundary/performance tests: leap-century rules, years 0001/9999,
  microsecond edges, zero durations and the exact `timedelta`
  ceiling, `next_transition` strictness at the transition instant,
  and a max-size (1000-item) batch performance guard (~0.1s locally).
  Tests: 58 (was 39). Example batch in `examples/batch.json`.

## 0.2.0 — 2026-12-27

- New `next-transition` command and `next_transition()` API: find when a
  zone next changes UTC offset (gap or fold), detected by scanning and
  bisecting the offset — no transition tables. Zones with no transition
  in the next two years (e.g. `Asia/Shanghai`) report that plainly.
- `--version` flag and `__version__` / `__all__` exports.
- Packaging: `pyproject.toml` (setuptools, `foldline` console script),
  ready to build a wheel/sdist. Not yet published to PyPI.
- Historical offset seconds and microseconds are preserved end to end
  (e.g. `Europe/Amsterdam` `+00:19:32` before 1937); `describe()` now
  also reports `offset_seconds` and `iso`, and epoch is exact.
- Deterministic agent tool API: `verify_time()` + `TOOL_SCHEMA` +
  `examples/agent_tool.py`; gap/fold inputs return `status: "refused"`
  with both candidates instead of a guess.
- `resolve()` rejects unknown fold/gap policies; `classify()` validates
  its inputs. CI on Python 3.9/3.12. Tests: 39, all against real IANA
  tzdb transitions.

## 0.1.0 — 2026-12-21

- Initial release (Code Olympics Winter Championship 2026): `classify`,
  `convert` and `add` commands with refuse-by-default gap/fold handling,
  wall vs absolute duration addition, strict parsers, `--json` output
  and distinct exit codes (0 ok, 2 bad input, 3 refused).
