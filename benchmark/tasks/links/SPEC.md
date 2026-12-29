# Short links

A web service that makes short links and counts how often they are used, and a small program to look after them on the command line. Both work with the same folder of
data, also at the same time: what one of them changes, the other one knows at once.

## Starting the service

`python3 server.py --port PORT --data DIR` listens on 127.0.0.1. Everything it has to remember goes into the folder `DIR`, which is made if it isn't there.

It can be killed at any moment and started again with the same `DIR`. Everything it had answered with success is still there then, clicks too. Requests can arrive at the
same time.

## Making and changing links

What's under `/api` takes and gives JSON in UTF-8, and says `Content-Type: application/json`. An error is `{"error": CODE}`, with the codes from this text. Whatever doesn't
exist there is 404 `not_found`.

A link is `{"name", "url", "title", "uses", "clicks"}`.

`POST /api/links` with `{"url"}` and possibly `"name"`, `"title"` and `"uses"` makes one, and answers 201 with it.

- `url` is where it leads: a text that begins with `http://` or `https://`, has something after that, and has no spaces in it. Otherwise it's 400 `bad_url`, also if it's missing.
- `name` is what stands after the slash in the short link. It has 3 to 30 characters, which are letters from a to z, digits and `-`. Capital letters are fine, but become small ones.
  Everything else is 400 `bad_name`, and so is `api`. If there is no `name`, the service makes one up, with 6 characters.
- `title` is any text, and empty if it's missing. If it isn't a text, it's 400 `bad_title`.
- `uses` is how often the link works: a whole number of 1 or more, or `null` if there is no limit. It's `null` if it's missing. Otherwise it's 400 `bad_uses`.
- A name that another link has is 409 `taken`.

If several of these apply, the first one counts. A body that isn't a JSON object is 400 `bad_json`.

`GET /api/links/NAME` answers with the link.

`PATCH /api/links/NAME` changes the `url`, the `title` or the `uses`, whichever are in the body, by the same rules, and answers 200 with the link. The name can't be changed: a body that
has one is 400 `bad_name`. If anything is wrong, nothing is changed.

`DELETE /api/links/NAME` answers 204 without a body. The name can be used again after that, and the new link begins with 0 clicks.

`GET /api/links` answers `{"links": […]}` with all of them, ordered by name. With `?q=TEXT`, it's only those that have this text in their name, their url or their title, whether in capital
letters or small ones. With `?sort=clicks`, those with the most clicks come first, and those with the same number are ordered by name. Both work together.

## Using a link

`GET /NAME` answers 302 with the url in the header `Location`, and counts as a click. Capital letters in the name don't matter. A `HEAD` request gets the same answer, but isn't a click.

- If there is no such link, it's 404.
- A link that has as many clicks as its `uses`, or more, answers 410, and that isn't a click. It never works more often than that, also if many come at the same time. With a higher
  limit it works again.
- What comes after a `?` in the request is added to the url: after a `?` if the url has none, and after a `&` if it has one. If the url has a part that begins with `#`, that
  stays at the end. So with the url `https://example.org/a?x=1#top`, `GET /NAME?y=2` leads to `https://example.org/a?x=1&y=2#top`.

`GET /api/links/NAME/sources` answers `{"sources": [{"host", "clicks"}, …]}`: the sites where the clicks came from. `host` is the host in the request's `Referer` header, in small letters and
without a port, or an empty text if there was no such header. Those with the most clicks come first, and those with the same number are ordered by host.

## The page

`GET /` answers with a page in HTML, in UTF-8, that has a table with all links, those with the most clicks first and those with the same number ordered by name. Each link is a row (`<tr>`) with four
cells (`<td>`): the name, the title, the url and the clicks. The name is a link to `/NAME`. The column titles are in `<th>`. Texts are shown as they are, so nobody can
bring HTML into the page with a title.

## On the command line

`python3 links.py --data DIR COMMAND` works with the folder itself, whether the service is running or not. `DIR` is made if it isn't there.

- `list` prints one line for each link, ordered by name: the name, the clicks and the url, with a tab between them.
- `import FILE` adds the links of a CSV file in UTF-8. Its first line has the names of the columns, which can come in any order: `name`, `url`, and possibly `title` and `uses`. Other columns are
  ignored. An empty field is as if it was missing. A row that can't be added is left out, and `Row N: CODE` is printed on stderr, with the code that the service would answer. The row
  after the names of the columns is row 1. At the end it prints `Imported N`, with the number of links that were added. The exit code is 1 if a row was left out, and otherwise 0.
- `export` prints all links as CSV, ordered by name. The first line is `name,url,title,uses,clicks`. Without a limit, `uses` is empty. What it prints can be imported again, and gives the same links
  with 0 clicks.
- `delete NAME` deletes a link. If there is no such link, it says so on stderr, and the exit code is 1.
