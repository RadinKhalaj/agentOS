# Mustache templates

A template engine that follows the standard, the Mustache spec 1.4, to the letter. The standard's text is in `STANDARD.md`.

- The file `stache.py` has a function `render(template: str, data, partials: dict[str, str] | None = None) -> str`.
- All of the standard counts: variables (escaped, `{{{raw}}}` and `{{&raw}}`), dotted names, the implicit iterator `{{.}}`, sections, inverted
  sections, comments, partials with their indentation, other delimiters, and which tags leave no trace of their line.
- Two of the optional parts count as well: inheritance (`{{<parent}}`, `{{$block}}`) and dynamic names (`{{>*name}}`). Lambdas don't.
- Escaping turns `&`, `<`, `>` and `"` into `&amp;`, `&lt;`, `&gt;` and `&quot;`. What isn't there or is `None` gives nothing.

It gets checked with the standard's official test collection.
