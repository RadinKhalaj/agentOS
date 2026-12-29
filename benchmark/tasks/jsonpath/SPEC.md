# JSONPath

A query language for JSON that follows the standard, JSONPath as it's described in RFC 9535, to the letter. The standard's text is in `STANDARD.md`,
together with that of the regular expressions it uses (RFC 9485).

- The file `jsonpath.py` has a function `find(query: str, data) -> list`. It returns the values that the query finds. The data is what `json.loads` makes of a text.
- A function `locate(query: str, data) -> list[str]` says where these values are: their normalized paths, in the same order as `find` gives the values.
- Where the standard leaves the order open, any order that it allows is fine.
- All of the standard counts: all selectors and segments, filters with comparisons, `&&`, `||`, `!` and parentheses, and the functions `length`, `count`, `match`,
  `search` and `value`.
- A query that isn't well-formed and valid raises `jsonpath.QueryError`, a kind of `ValueError`, in both functions, and whatever the data is. A valid query never raises anything.

It gets checked with the standard's official test collection.
