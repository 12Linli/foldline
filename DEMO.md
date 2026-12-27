# Foldline — live demo transcript

Real terminal output, generated 2026-12-21. Reproduce with the commands shown.

```console
$ python3 foldline.py classify "2026-11-01 01:30" America/New_York
2026-11-01 01:30 in America/New_York: fold
  2026-11-01 01:30:00 -04:00 (EDT) = 2026-11-01 05:30:00 UTC
  2026-11-01 01:30:00 -05:00 (EST) = 2026-11-01 06:30:00 UTC
```

```console
$ python3 foldline.py convert "2026-11-01 01:30" America/New_York --to Asia/Shanghai --fold both
2026-11-01 01:30:00 -04:00 America/New_York  ->  2026-11-01 13:30:00 +08:00 Asia/Shanghai  (2026-11-01 05:30:00 UTC)
2026-11-01 01:30:00 -05:00 America/New_York  ->  2026-11-01 14:30:00 +08:00 Asia/Shanghai  (2026-11-01 06:30:00 UTC)
```

```console
$ python3 foldline.py convert "2026-03-08 02:30" America/New_York --to UTC --gap shift
2026-03-08 03:30:00 -04:00 America/New_York  ->  2026-03-08 07:30:00 +00:00 UTC  (2026-03-08 07:30:00 UTC)
```

```console
$ python3 foldline.py add "2026-03-08 00:30" America/New_York PT2H --mode absolute
2026-03-08 00:30:00 -05:00 America/New_York + PT2H (absolute) = 2026-03-08 03:30:00 -04:00
note: wall-clock and absolute addition disagree here (a DST transition is crossed); wall lands in a gap/fold
```

```console
$ python3 foldline.py classify "2011-12-30 12:00" Pacific/Apia
2011-12-30 12:00 in Pacific/Apia: gap
```

```console
$ python3 -m unittest discover -s tests
............................
----------------------------------------------------------------------
Ran 28 tests in 0.494s

OK
```


## Maintenance additions (post-competition)

Calendar-guard booking example — verify first, write only on a
unique instant:

```console
$ python3 examples/calendar_guard.py
Ordinary time: booked (writes: 1)
    booked 2026-06-15 12:00:00 -04:00 = 2026-06-15 16:00:00 UTC
Gap: never occurs: needs_new_time (writes: 0)
Fold: occurs twice, not yet answered: needs_choice (writes: 0)
    candidate 2026-11-01 05:30:00 UTC (-04:00, 2026-11-01 13:30:00 Asia/Shanghai)
    candidate 2026-11-01 06:30:00 UTC (-05:00, 2026-11-01 14:30:00 Asia/Shanghai)
Fold: user answered 'later': booked (writes: 1)
    booked 2026-11-01 01:30:00 -05:00 = 2026-11-01 06:30:00 UTC
Fold: user cancelled: cancelled (writes: 0)
calendar holds 2 event(s)
```

Current test suite (the 28-test transcript above is the original
2026-12-21 run):

```console
$ python3 -m unittest discover -s tests
................................................................................
----------------------------------------------------------------------
Ran 80 tests

OK
```
