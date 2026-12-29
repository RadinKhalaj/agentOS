# JMESPath

A query language for JSON that follows the standard, JMESPath as it's described at jmespath.org, to the letter. The standard's text is
in `STANDARD.md`.

- The file `jmes.py` has a function `search(expression: str, data)`. It returns what the expression finds in the data. Both the data and
  the result are what `json.loads` makes of a text, so nothing found is `None`.
- All of the standard counts: identifiers with and without quotes, sub-expressions, indexes, slices, projections of all kinds
  (list, object, flatten, filter), pipes, multi-select lists and hashes, literals, raw strings, comparisons, `&&`, `||`, `!`, parentheses,
  `@`, expression references, and all built-in functions.
- What isn't allowed raises `jmes.QueryError`, a kind of `ValueError`. Its attribute `kind` is the standard's name for it: `syntax`,
  `invalid-type`, `invalid-arity`, `invalid-value` or `unknown-function`.

It gets checked with the standard's official test collection.
