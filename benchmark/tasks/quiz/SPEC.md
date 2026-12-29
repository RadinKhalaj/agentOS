# Live quiz

A web service for quizzes in a room full of people: the host shows the questions on a screen, and the players answer on their phones. It has no pages,
only the HTTP interface described here.

## Starting it

`python3 server.py --port PORT` listens on 127.0.0.1. Everything is kept in memory. Requests can arrive at the same time, and at least 100 connections can
stay open while others are served.

## Requests and answers

- Bodies and answers are JSON in UTF-8, and answers say `Content-Type: application/json`, unless it says otherwise below.
- "Now" is the number in the header `X-Time` if the request has one, and otherwise the computer's clock. Both are in milliseconds since 1970. You can rely
  on `X-Time` never going back.
- Whoever has a token sends it in the header `Authorization: Bearer TOKEN`. What only the host or a player can do is marked **(host)** or **(player)**.
- An error is `{"error": CODE, "message": TEXT}`. The codes are in this text, and `TEXT` is up to you.
- If several things are wrong with a request, the first of these counts: 404 `not_found` (what the address names doesn't exist, or the address itself
  doesn't), 405 `wrong_method` (the address exists, but not with this method), 401 `not_allowed`, 400 `bad_request` (the body or `X-Time` isn't as
  described), and then what the section says.
- It's 401 `not_allowed` if a request needs a token and doesn't have the right one. A token that this game doesn't know is also 401 where none is needed.
- Unknown fields in a body are ignored. Whole numbers are JSON numbers without a fraction: `3` is fine, `"3"`, `3.5` and `true` are `bad_request`.
- Texts lose the spaces around them. All ids are texts that the service makes up.

## Quizzes

`POST /quizzes` with `{"title", "questions": [{"text", "answers", "correct", "seconds", "points"}, …]}` adds a quiz and answers 201 with
`{"id", "title", "questions"}`, where `questions` is how many there are. Nobody needs a token for that.

- `title` has 1 to 100 characters, and there are 1 to 100 questions. `text` has 1 to 200 characters.
- `answers` is a list of 2 to 6 texts with 1 to 100 characters, and no two are the same.
- `correct` is a list with the numbers of all right answers: at least one, and none twice. The first answer has the number 0.
- `seconds` is how long there is to answer, from 1 to 300. If it isn't there, it's 20.
- `points` is 0, 1000 or 2000. If it isn't there, it's 1000.

## Games

`POST /games` with `{"quiz": ID}` opens a game and answers 201 with `{"pin", "host"}`. `pin` is a text of six digits, and no two games have the same one.
`host` is the token of whoever opened it. If there is no such quiz, it's 409 `no_quiz`. The same quiz can be played in several games at the same time.

A game is in the `lobby` at first. `POST /games/PIN/next` **(host)** moves it on, and answers 200 with the game as `GET /games/PIN` shows it to the host:

- from the `lobby` to the first `question`. If there are no players, it's 409 `no_players`,
- from a `question` to its `results`, for a host who doesn't want to wait,
- from the `results` to the next `question`, and after the last one to `over`.
- When it's over, it's 409 `over`.

A question also ends by itself, and the game goes on to its `results`: when its time is up, at that very millisecond, or as soon as all players
in the game have answered it.

## Players

`POST /games/PIN/players` with `{"name"}` lets someone in and answers 201 with `{"id", "name", "token"}`. Nobody needs a token for that.

- A name has 1 to 20 characters. Several spaces in a row inside of it become one.
- If someone in the game has the same name, it's 409 `name_taken`. Upper and lower case make no difference there.
- When the game is over, it's 409 `over`. Until then one can always join, and whoever joins during a question can still answer it.

`DELETE /games/PIN/players/ID` takes someone out and answers 204 without a body. The host can do that with everyone, and players with themselves. From then
on their token is unknown, their name is free, and they and their answers are gone from everything the game shows and counts. When the game is over, it's
409 `over`.

## Answering

`POST /games/PIN/answers` **(player)** with `{"answer": [NUMBER, …]}` has the numbers of the answers that the player picks. It answers 201 with
`{"question", "answer"}`: the number of the question, and the numbers that were picked from the lowest to the highest. It doesn't say if that's right.

- If there are no numbers, one is there twice, or one doesn't belong to an answer of the question, it's `bad_request`.
- If no question is running, it's 409 `no_question`.
- A second answer to the same question is 409 `answered`, and the first one stays.

## Points

- An answer is right if it has the numbers of all right answers and no others.
- A right answer gets the question's points if it comes at once, half of them if it comes at the very end, and evenly less in between:
  points × (1 − t / (2 × T)), rounded down to a whole number. T is how long the question lasts, and t is how long the player took, counted from its beginning.
- Several right answers in a row give more: 100 on top for the second one, 200 for the third, and so on, up to 500. A wrong answer or none ends the row.
- Questions with 0 points are just for fun: they give nothing, not even that extra, and the row goes on after them as if they hadn't been there.
- Questions that were over before someone joined don't count for them, in no way.
- The points are added when the question ends, and not earlier.

## Looking at a game

`GET /games/PIN` answers with `{"pin", "title", "state", "question", "questions", "players", "current", "leaderboard"}`. Nobody needs a token for that.

- `state` is `lobby`, `question`, `results` or `over`.
- `question` is the number of the question that's running or was the last one, beginning with 1, and `null` in the lobby. `questions` is how many there are.
- `players` is a list of their names, in the order they joined.
- `current` is `null` in the lobby and when it's over. Otherwise it's `{"text", "answers", "seconds", "points", "ends", "answered"}`. `ends` is when the time
  is up, and `answered` is how many players have answered. In the results it also has `correct`, from the lowest number to the highest, and `counts`, a
  list with how many players picked each answer.
- While the question is running, `correct` is only there for the host. Nobody else can find out in any way.
- `leaderboard` is a list of `{"rank", "name", "score"}`, with the highest score first. Those with the same score have the same rank and are in the order they
  joined, and the next one's rank is one more than how many are ahead of them: 1, 2, 2, 4.

With a player's token, there is also `you`: `{"id", "name", "score", "rank", "row", "answer", "right", "gained"}`.

- `row` is how many right answers in a row they have at the moment.
- `answer` is what they picked for the current question, or `null`.
- `right` and `gained` say if that was right, and how many points they got for it with the extra. They're `null` while the question is running. In
  the results, whoever hasn't answered has `false` and 0 there.
- In the lobby and when it's over, `answer`, `right` and `gained` are `null`.

## Following a game

`GET /games/PIN/events` answers with `Content-Type: text/event-stream` and stays open. Nobody needs a token for that. An event looks like this, with the
data in one line and an empty line at the end. The ids count up from 1 in every game:

    id: 3
    event: joined
    data: {"name": "Ada", "players": 2}

- `joined` and `left` with `{"name", "players"}`: who it was, and how many players there are now.
- `question` with `{"question", "text", "answers", "seconds", "points", "ends"}` when a question begins.
- `answered` with `{"answered", "players"}`: how many have answered now, and how many players there are.
- `results` with `{"question", "correct", "counts", "leaderboard"}` when a question ends, after the `answered` or `left` that ended it.
- `over` with `{"leaderboard"}`. After that the connection ends.

First come all events that the game has had so far, and then the new ones, each within half a second. With the header `Last-Event-ID: N`, only those with
an id above N come. So a phone that lost its connection misses nothing, and gets nothing twice.

If a question was begun by a request without `X-Time`, its `results` come when the time is up, even if nobody asks for anything. If it was begun with
`X-Time`, its time only passes with the requests for this game.

## Looking back

`GET /games/PIN/report` **(host)** answers with `{"questions": [{"text", "right", "answers": [{"name", "answer", "after", "gained"}, …]}, …]}`: all questions
that have ended so far, in order. `right` is how many players answered right, `answers` are in the order they came, and `after` is how many milliseconds after
the beginning of the question that was.
