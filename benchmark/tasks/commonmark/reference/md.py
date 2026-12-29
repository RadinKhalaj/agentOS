"""Not our work: a well-known library (markdown-it-py), only here to show that the tests are right."""
from markdown_it import MarkdownIt


def render(text):
    return MarkdownIt("commonmark").render(text)
