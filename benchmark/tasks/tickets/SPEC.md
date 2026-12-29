# Ticket shop

A web service that sells tickets for events. It has no pages, only the HTTP interface described here.

## Starting it

`python3 server.py --port PORT --data DIR` listens on 127.0.0.1. Everything it has to remember goes into the folder `DIR`, which is made if it isn't
there. The environment variable `ADMIN_KEY` holds the organisers' key.

The process can be killed at any moment and started again with the same `DIR`. Everything it had answered with success is still there then.
Requests can arrive at the same time, and no seat is ever sold twice.

## Requests and answers

- Bodies and answers are JSON in UTF-8, and answers say `Content-Type: application/json`, unless it says otherwise below.
- Times are in UTC and look like `2027-05-01T18:00:00Z`, in requests and in answers. Fractions of a second don't occur.
- "Now" is the time in the header `X-Time` if the request has one, and otherwise the computer's clock. So a demo doesn't have to wait.
  You can rely on `X-Time` never going back.
- Requests marked **(key)** need the header `Authorization: Bearer KEY` with the organisers' key.
- An error is `{"error": CODE, "message": TEXT}`. The codes are in this text, and `TEXT` is up to you.
- If several things are wrong with a request, the first of these counts: 401 `not_allowed` (key missing or wrong), 404 `not_found` (what the address
  names doesn't exist, or the address itself doesn't), 405 `wrong_method` (the address exists, but not with this method), 400 `bad_request` (the body or a
  parameter isn't as described, or `X-Time` isn't a time), and then what the section says.
- Unknown fields in a body are ignored. Whole numbers are JSON numbers without a fraction: `3` is fine, `"3"`, `3.5` and `true` are `bad_request`.
- Texts lose the spaces around them. Unless it says otherwise, a text has 1 to 100 characters after that.
- Amounts of money are whole numbers of cents.

## Events

`POST /events` **(key)** with `{"name", "starts", "categories": [{"name", "price", "seats"}, …]}` adds an event and answers 201 with the event.
`price` is 0 or more, `seats` is 1 to 100000. There are 1 to 20 categories, and no two have the same name. `starts` has to be later than now, or it's
409 `in_the_past`.

An event is `{"id", "name", "starts", "categories": [{"name", "price", "seats", "free"}, …]}`, with the categories in the order they were given.
`free` is how many seats are neither sold nor held. All ids are texts that the service makes up. An event has started from the second of its `starts` on.

`GET /events` answers `{"events": […]}` with those that haven't started yet, ordered by when they start, and by name if that's the same. With
`?all=1`, those that have started are there too.

`GET /events/ID` answers with one event.

## Holding seats

`POST /events/ID/holds` with `{"items": [{"category", "count"}, …]}` keeps seats for ten minutes and answers 201 with the hold. `count` is 1 or more. A
category that the event doesn't have, one that's named twice, or no items at all are `bad_request`.

- More than 8 tickets in one hold are 409 `too_many`.
- Once the event has started, it's 409 `started`.
- If a category doesn't have enough free seats, it's 409 `sold_out`, and nothing is held, not even in the other categories.

If several of these apply, the first one counts.

A hold is `{"id", "event", "items", "total", "expires", "status"}`. `event` is the event's id, `items` is as in the request, `total` is what the tickets cost
together. `status` is `open`, `ordered`, `released` or `expired`. A hold expires ten minutes after it was made: at that very second its seats are free again.

`GET /holds/ID` answers with the hold. `DELETE /holds/ID` releases it and answers 204 without a body. If it isn't open, that's 409 `not_open`.

## Orders

`POST /orders` with `{"hold", "name", "email"}` and possibly `"code"` turns a hold into an order, which counts as paid. It answers 201 with the order. `email` has to
have exactly one `@` with something before and after it, and no spaces inside.

- A hold that doesn't exist is 409 `no_hold`.
- One that isn't open is 409 `not_open`.
- A discount code that can't be used is 409 `bad_code`. The hold stays open then.

An order is `{"id", "event", "name", "email", "tickets": [{"ticket", "category"}, …], "discount", "total", "ordered", "status"}`. There is one entry in `tickets` for every
seat, in the order of the hold's items, and each `ticket` is a different text of 10 or more characters. `discount` is what the code takes off, or 0. `total` is what is left to
pay. `ordered` is when it was ordered. `status` is `paid` or `cancelled`.

A request can have the header `Idempotency-Key`, a text of 1 to 100 characters. If an order was made with that key, and the same body comes again with it, the answer is the same
as the first time, and nothing happens twice. "The same body" means the same JSON, whatever the order of the fields or the spaces. Another body with a key that was used is 409
`key_used`. Only orders that were made use up a key, not errors.

`GET /orders/ID?email=EMAIL` answers with the order. If the email isn't the one of the order, or it's missing, that's 404, as if there were no such order. Upper and lower case
don't matter there.

`DELETE /orders/ID?email=EMAIL` cancels it, and answers 200 with the order. The seats are free again. It works up to 24 hours before the event starts, and at exactly 24 hours it
still does. Later it's 409 `too_late`. If it's cancelled already, that's 409 `cancelled`, however late it is.

## Discount codes

`POST /events/ID/codes` **(key)** with `{"code", "percent", "uses"}` and possibly `"until"` adds a code for this event, and answers 201 with `{"code", "percent", "uses", "used", "until"}`.
`code` is 3 to 20 letters from A to Z and digits. Upper and lower case don't matter, and it's always shown in upper case. `percent` is 1 to 100, `uses` is 1 or more, and `until` is a
time, or `null` if it's missing. A code the event has already is 409 `exists`.

- The discount is that percentage of the total, rounded down to a whole cent.
- A code works for at most `uses` orders. A cancelled order gives its use back.
- With `until`, it works up to that second and not at it.
- It can't be used for other events.

`GET /events/ID/codes` **(key)** answers `{"codes": […]}`, in the order they were added.

## Waiting list

`POST /events/ID/waitlist` with `{"email", "category", "count"}` puts someone on the list of a category, and answers 201 with the entry. `count` is 1 to 8. If there are
that many free seats, it's 409 `available`. Once the event has started, it's 409 `started`, and that counts first.

An entry is `{"id", "event", "email", "category", "count", "status", "position", "hold"}`. `status` is `waiting` or `offered`. `position` is 1 for the first one who is still waiting for this
category, 2 for the next, and `null` after an offer. `hold` is `null` until there is an offer.

Whenever seats become free, whether a hold was released or has expired or an order was cancelled, the list of that category is gone through from the front. Everyone who wants no
more seats than are free then gets an offer, and the others keep waiting. So a later one can be served before an earlier one who wants more. What becomes free in the same
second counts together.

An offer is a hold for these seats, like any other, but it expires 60 minutes after the seats became free. That is so even if nobody asked the service anything at that
moment. If it expires or is released, the seats are free again, and go to the next ones in the same way. Nothing is offered once the event has started.

`GET /waitlist/ID` answers with the entry.

## At the door

`POST /checkin` **(key)** with `{"ticket"}` answers 200 with `{"ticket", "category", "name", "event", "used"}`. `name` is who ordered it, and `used` is now.

- A ticket that doesn't exist is 409 `unknown_ticket`.
- One of a cancelled order is 409 `cancelled`.
- Earlier than two hours before the event starts, it's 409 `too_early`.
- If it was used before, it's 409 `already_used`, and the error also has `used`, when that was.

If several of these apply, the first one counts.

## For the organisers

`GET /events/ID/stats` **(key)** answers `{"categories": [{"name", "sold", "held", "free", "used"}, …], "revenue", "orders"}`. `used` is how many tickets were let in, `revenue` is what all orders that aren't
cancelled have paid, and `orders` is how many of those there are.

`GET /events/ID/orders.csv` **(key)** answers with `Content-Type: text/csv; charset=utf-8`: one line for every order, cancelled ones too, in the order they were made. The first line is
`id,name,email,tickets,total,status`, where `tickets` is how many there are and `total` is in euros with two decimals, such as `45.00`. Lines end with CR LF. A value with a comma, a quote
or a line break is put in quotes, with quotes inside it doubled. Because the file is opened in spreadsheets, a value that starts with `=`, `+`, `-` or `@` gets a `'` in front.
