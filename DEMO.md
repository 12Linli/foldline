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

