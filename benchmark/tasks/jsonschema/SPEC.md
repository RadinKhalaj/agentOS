# JSON Schema validator

A validator that follows the standard, JSON Schema draft 2020-12, to the letter. The standard's text is in `STANDARD.md`.

- The file `jsv.py` has a function `valid(schema, instance, documents=None) -> bool`: whether the instance fits the schema. Both are
  what `json.loads` makes of a text.
- `documents` is a dictionary with other schemas by their address. `$ref`, `$dynamicRef` and `$schema` may point to them. The standard's own
  meta-schemas are in there too. Nothing is ever fetched from the network.
- All keywords of the vocabularies core, applicator, unevaluated and validation count, with all the rules for `$id`, `$anchor`,
  `$dynamicAnchor` and relative addresses.
- `format` and the `content…` keywords only describe. They never make anything invalid.
- If `$schema` names a meta-schema whose `$vocabulary` leaves out a vocabulary, the keywords of that vocabulary don't count.
- Unknown keywords are ignored, and nothing inside them is a schema.
- Patterns are ECMA-262 with Unicode, so `\p{Letter}` works, and `\d` is only 0 to 9.

It gets checked with the standard's official test collection.
