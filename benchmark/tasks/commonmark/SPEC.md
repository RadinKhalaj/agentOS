# Markdown to HTML

A converter from Markdown to HTML that follows the standard, CommonMark 0.31.2, to the letter. The standard's text is in `STANDARD.md`,
without its examples.

- The file `md.py` has a function `render(text: str) -> str`. It takes a whole document and returns its HTML.
- All of the standard counts: tabs, every kind of block and every way of nesting them, lazy continuation lines, tight and loose
  lists, link reference definitions, all inline elements and which of them win over others, entities, and raw HTML.
- Nothing beyond the standard: no tables, no strikethrough, no links without `<` and `>`.
- The HTML looks like in the standard's own examples: `<br />`, `<hr />`, `<img src="a.png" alt="A" title="B" />`,
  `<code class="language-ruby">`, and `"` in text becomes `&quot;`.

It gets checked with all examples of the standard. Line breaks and spaces that make no difference in HTML don't matter.
