# TOML reader

A reader for configuration files that follows the standard, TOML 1.0.0, to the letter. The standard's text is in `STANDARD.md`.

- The file `tomlread.py` has a function `loads(data: bytes) -> dict`. It takes a whole document and returns what's in it.
- Values become `str`, `int`, `float`, `bool`, `list` and `dict`. Dates and times become `datetime.datetime` (with a time zone
  if there's an offset, without one if there's none), `datetime.date` and `datetime.time`. Fractions of a second are kept to
  the microsecond, and what's beyond is cut off.
- Everything the standard doesn't allow raises `ValueError`: wrong syntax, keys and tables that are defined twice, control
  characters, dates and times that don't exist, bytes that aren't UTF-8, and so on. No other exception ever comes out.
- It's written from scratch: `tomllib` and other readers aren't used, not even inside a `try`.

It gets checked with the standard's official test collection: documents that are valid, with what's in them, and documents that aren't.
