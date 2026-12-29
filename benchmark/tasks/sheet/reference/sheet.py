"""One way to do it: formulas become trees, and after a change everything is calculated once, in an order in which what a formula needs comes before it."""
import csv
import io
import json
import math
import re
from decimal import ROUND_HALF_UP, Decimal

ROWS, COLUMNS = 9999, 702
ADDRESS = re.compile(r"(\$?)([A-Za-z]{1,3})(\$?)(\d{1,9})")
NUMBER = re.compile(r"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*(%?)\s*")
TOKEN = re.compile(r"""\s*(?:(?P<text>"(?:[^"]|"")*")|(?P<error>\#(?:REF!|DIV/0!|VALUE!|NAME\?|N/A|NUM!|CYCLE!|ERROR!))|(?P<cell>\$?[A-Za-z]{1,3}\$?\d+(?![A-Za-z0-9_(.]))
    |(?P<number>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|(?P<name>[A-Za-z_][A-Za-z0-9_.]*)|(?P<sign><>|<=|>=|[-+*/^&=<>%(),:]))""", re.X)


class Bad(Exception):
    """An error of a formula."""

    def __init__(self, code):
        self.code = code


class Error(str):
    """An error as a value, so that it isn't mixed up with a text that looks the same."""


def letters(n):
    text = ""
    while n:
        n, r = divmod(n - 1, 26)
        text = chr(65 + r) + text
    return text


def column(text):
    n = 0
    for c in text.upper():
        n = n * 26 + ord(c) - 64
    return n


def inside(row, col):
    return 1 <= row <= ROWS and 1 <= col <= COLUMNS


def place(address):
    m = ADDRESS.fullmatch(address) if isinstance(address, str) and "$" not in address else None
    if not m or not inside(at := int(m[4]), col := column(m[2])):
        raise ValueError(f"not an address: {address!r}")
    return at, col


def area(text):
    a, _, b = text.partition(":")
    (r1, c1), (r2, c2) = place(a), place(b or a)
    return min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


def typed_number(text):
    if m := NUMBER.fullmatch(text):
        n = float(m[1])
        if math.isfinite(n):
            n = n / 100 if m[2] else int(n) if n == int(n) and abs(n) < 2 ** 53 else n
            return n
    return None


def typed(text):
    """What a text that isn't a formula is worth."""
    if text.startswith("'"):
        return text[1:]
    n = typed_number(text)
    if n is not None:
        return n
    return {"TRUE": True, "FALSE": False}.get(text.strip().upper(), text) if text else None


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def show(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, str):
        return str(v)
    if v == int(v):
        return str(int(v))
    d = Decimal(f"{v:.9e}")
    text = f"{d:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


# ---- formulas ----

class Range:
    def __init__(self, r1, c1, r2, c2):
        self.r1, self.c1, self.r2, self.c2 = min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


def tokens(text):
    out, at, text = [], 0, text.rstrip()
    while at < len(text):
        m = TOKEN.match(text, at)
        if not m:
            raise Bad("#ERROR!")
        out.append((m.lastgroup, m[m.lastgroup], m.start(m.lastgroup)))
        at = m.end()
    return out


class Parser:
    def __init__(self, text):
        self.t, self.i, self.uses = tokens(text), 0, []
        self.tree = self.level(0)
        if self.i < len(self.t):
            raise Bad("#ERROR!")

    def peek(self):
        return self.t[self.i][1] if self.i < len(self.t) and self.t[self.i][0] == "sign" else None

    def need(self, sign):
        if self.peek() != sign:
            raise Bad("#ERROR!")
        self.i += 1

    LEVELS = (("=", "<>", "<", "<=", ">", ">="), ("&",), ("+", "-"), ("*", "/"), ("^",))

    def level(self, n):
        if n == len(self.LEVELS):
            return self.percent()
        left = self.level(n + 1)
        while (op := self.peek()) in self.LEVELS[n]:
            self.i += 1
            left = ("op", op, left, self.level(n + 1))
        return left

    def percent(self):
        x = self.sign()
        while self.peek() == "%":
            self.i += 1
            x = ("percent", x)
        return x

    def sign(self):
        if (op := self.peek()) in ("-", "+"):
            self.i += 1
            return ("sign", op, self.sign())
        return self.part(False)

    def address(self, text):
        m = ADDRESS.fullmatch(text)
        return (int(m[4]), column(m[2])) if m and inside(int(m[4]), column(m[2])) else None

    def part(self, ranges):
        if self.i >= len(self.t):
            raise Bad("#ERROR!")
        kind, text, _ = self.t[self.i]
        self.i += 1
        if kind == "number":
            n = float(text)
            return ("value", n if math.isfinite(n) else Error("#NUM!"))
        if kind == "text":
            return ("value", text[1:-1].replace('""', '"'))
        if kind == "error":
            return ("value", Error(text))
        if kind == "cell":
            here = self.address(text)
            if self.peek() == ":":
                self.i += 1
                if not ranges or self.i >= len(self.t) or self.t[self.i][0] != "cell":
                    raise Bad("#ERROR!")
                there = self.address(self.t[self.i][1])
                self.i += 1
                if not here or not there:
                    return ("value", Error("#REF!"))
                r = Range(*here, *there)
                self.uses.append(r)
                return ("range", r)
            if not here:
                return ("value", Error("#REF!"))
            self.uses.append(Range(*here, *here))
            return ("cell", here)
        if kind == "name":
            if self.peek() == "(":
                self.i += 1
                return self.call(text.upper())
            return ("value", {"TRUE": True, "FALSE": False}.get(text.upper(), Error("#NAME?")))
        if text == "(":
            x = self.level(0)
            self.need(")")
            return x
        raise Bad("#ERROR!")

    def call(self, name):
        args = []
        if self.peek() == ")":
            self.i += 1
        else:
            while True:
                args.append(self.argument())
                if self.peek() == ",":
                    self.i += 1
                    continue
                self.need(")")
                break
        if name not in FUNCTIONS:
            return ("value", Error("#NAME?"))
        low, high, _ = FUNCTIONS[name]
        if not low <= len(args) <= high:
            raise Bad("#ERROR!")
        return ("call", name, args)

    def argument(self):
        if self.i + 1 < len(self.t) and self.t[self.i][0] == "cell" and self.t[self.i + 1][1] == ":":
            x = self.part(True)
            if self.peek() not in (",", ")"):
                raise Bad("#ERROR!")
            return x
        return self.level(0)


def number(v):
    if isinstance(v, Error):
        raise Bad(v)
    if isinstance(v, str):
        v = typed_number(v)
        if v is None:
            raise Bad("#VALUE!")
    return int(v) if isinstance(v, bool) else v or 0


def string(v):
    if isinstance(v, Error):
        raise Bad(v)
    return show(v)


def truth(v):
    if isinstance(v, Error):
        raise Bad(v)
    if isinstance(v, str):
        if v.upper() not in ("TRUE", "FALSE"):
            raise Bad("#VALUE!")
        return v.upper() == "TRUE"
    return bool(v)


def fine(n):
    if isinstance(n, complex) or not math.isfinite(n) or abs(n) > 1e308:
        raise Bad("#NUM!")
    return n


def compare(a, b):
    """-1, 0 or 1."""
    if a is None and b is None:
        return 0
    for x, y, back in ((a, b, 1), (b, a, -1)):
        if x is None:
            return back * compare("" if isinstance(y, str) else False if isinstance(y, bool) else 0, y)
    kind = [2 if isinstance(v, bool) else 1 if isinstance(v, str) else 0 for v in (a, b)]
    if kind[0] != kind[1]:
        return -1 if kind[0] < kind[1] else 1
    if kind[0] == 1:
        a, b = a.casefold(), b.casefold()
    elif kind[0] == 0 and show(a) == show(b):
        return 0
    return (a > b) - (a < b)


def holds(op, c):
    return {"=": c == 0, "<>": c != 0, "<": c < 0, "<=": c <= 0, ">": c > 0, ">=": c >= 0}[op]


def operate(op, a, b):
    for v in (a, b):
        if isinstance(v, Error):
            raise Bad(v)
    if op == "&":
        return string(a) + string(b)
    if op in ("=", "<>", "<", "<=", ">", ">="):
        return holds(op, compare(a, b))
    a, b = number(a), number(b)
    if op == "/" or op == "^" and a == 0 and b < 0:
        if op == "^" or b == 0:
            raise Bad("#DIV/0!")
        return fine(a / b)
    try:
        return fine(float(a) ** b if op == "^" else a + b if op == "+" else a - b if op == "-" else a * b)
    except OverflowError:
        raise Bad("#NUM!") from None


def fits(condition):
    """What a condition of COUNTIF and SUMIF says about a cell."""
    if isinstance(condition, Error):
        raise Bad(condition)
    m = re.match(r"<>|<=|>=|=|<|>", condition) if isinstance(condition, str) else None
    op, want = (m[0], typed(condition[m.end():])) if m else ("=", typed(condition) if isinstance(condition, str) else condition)
    pattern = None
    if isinstance(want, str) and op in ("=", "<>") and re.search(r"[*?]", want):
        pattern = re.compile("".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in want), re.I | re.S)

    def fit(v):
        if isinstance(v, Error):
            return False
        if v is None:
            return op == "<>" and want is not None
        if pattern:
            return bool(isinstance(v, str) and pattern.fullmatch(v)) == (op == "=")
        same_kind = (isinstance(v, bool), isinstance(v, str)) == (isinstance(want, bool), isinstance(want, str))
        return holds(op, compare(v, want)) if same_kind or op in ("=", "<>") else False
    return fit


class Calculation:
    """Works out one formula, with the values of all others at hand."""

    def __init__(self, values):
        self.values = values

    def cells(self, r):
        """The values of a range, row by row."""
        return [self.values.get((i, j)) for i in range(r.r1, r.r2 + 1) for j in range(r.c1, r.c2 + 1)]

    def there(self, r):
        """Only those that aren't empty, which is quicker for big ranges."""
        if (r.r2 - r.r1 + 1) * (r.c2 - r.c1 + 1) <= len(self.values):
            return [(p, self.values[p]) for i in range(r.r1, r.r2 + 1) for j in range(r.c1, r.c2 + 1) if (p := (i, j)) in self.values]
        return sorted((p, v) for p, v in self.values.items() if r.r1 <= p[0] <= r.r2 and r.c1 <= p[1] <= r.c2)

    def value(self, x):
        kind = x[0]
        if kind == "value":
            return x[1]
        if kind == "cell":
            return self.values.get(x[1])
        try:
            if kind == "op":
                return operate(x[1], self.value(x[2]), self.value(x[3]))
            if kind == "sign":
                return -number(self.value(x[2])) if x[1] == "-" else number(self.value(x[2]))
            if kind == "percent":
                return number(self.value(x[1])) / 100
            if kind == "call":
                return FUNCTIONS[x[1]][2](self, *x[2])
        except Bad as e:
            return Error(e.code)
        return Error("#VALUE!")  # a range where a value belongs

    def numbers(self, args):
        out = []
        for a in args:
            if a[0] in ("range", "cell"):
                for _, v in self.there(a[1] if a[0] == "range" else Range(*a[1], *a[1])):
                    if isinstance(v, Error):
                        raise Bad(v)
                    if is_number(v):
                        out.append(v)
            else:
                out.append(number(self.value(a)))
        return out

    def area(self, a):
        if a[0] == "range":
            return a[1]
        if a[0] == "cell":
            return Range(*a[1], *a[1])
        v = self.value(a)
        raise Bad(v if isinstance(v, Error) else "#VALUE!")

    def num(self, a):
        return number(self.value(a))

    def text(self, a):
        return string(self.value(a))

    def whole(self, a):
        return math.trunc(self.num(a))


def f_average(c, *a):
    n = c.numbers(a)
    if not n:
        raise Bad("#DIV/0!")
    return fine(sum(n) / len(n))


def f_count(c, *a):
    return sum(is_number(v) for x in a for v in ([v for _, v in c.there(c.area(x))] if x[0] in ("range", "cell") else [c.value(x)]))


def f_counta(c, *a):
    return sum(v is not None for x in a for v in ([v for _, v in c.there(c.area(x))] if x[0] in ("range", "cell") else [c.value(x)]))


def f_if(c, test, then, otherwise=None):
    return c.value(then) if truth(c.value(test)) else c.value(otherwise) if otherwise else False


def f_iferror(c, v, instead):
    v = c.value(v)
    return c.value(instead) if isinstance(v, Error) else v


def f_round(c, n, digits=None):
    n, digits = c.num(n), c.whole(digits) if digits else 0
    return float(Decimal(repr(n)).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)) if abs(digits) < 300 else n if digits > 0 else 0


def f_sqrt(c, n):
    n = c.num(n)
    if n < 0:
        raise Bad("#NUM!")
    return math.sqrt(n)


def f_mod(c, n, by):
    n, by = c.num(n), c.num(by)
    if not by:
        raise Bad("#DIV/0!")
    return n - by * math.floor(n / by)


def counted(c, a):
    n = c.whole(a) if a else 1
    if n < 0:
        raise Bad("#VALUE!")
    return n


def f_left(c, text, n=None):
    return c.text(text)[:counted(c, n)]


def f_right(c, text, n=None):
    text, n = c.text(text), counted(c, n)
    return text[max(0, len(text) - n):]


def f_mid(c, text, start, n):
    text, start, n = c.text(text), c.whole(start), counted(c, n)
    if start < 1:
        raise Bad("#VALUE!")
    return text[start - 1:start - 1 + n]


def f_find(c, part, text):
    part, text = c.text(part), c.text(text)
    if part not in text:
        raise Bad("#VALUE!")
    return text.index(part) + 1


def f_substitute(c, text, old, new):
    text, old, new = c.text(text), c.text(old), c.text(new)
    return text.replace(old, new) if old else text


def f_concat(c, *a):
    return "".join(string(v) for x in a for v in (c.cells(x[1]) if x[0] == "range" else [c.value(x)]))


def f_countif(c, where, condition):
    r, fit = c.area(where), fits(c.value(condition))
    have = [v for _, v in c.there(r)]
    empty = (r.r2 - r.r1 + 1) * (r.c2 - r.c1 + 1) - len(have)
    return sum(map(fit, have)) + empty * fit(None)


def f_sumif(c, where, condition, sums=None):
    r, fit = c.area(where), fits(c.value(condition))
    s = c.area(sums) if sums else r
    total = 0
    for (i, j), v in c.there(Range(s.r1, s.c1, s.r1 + r.r2 - r.r1, s.c1 + r.c2 - r.c1)):
        if fit(c.values.get((i - s.r1 + r.r1, j - s.c1 + r.c1))):
            if isinstance(v, Error):
                raise Bad(v)
            total += v if is_number(v) else 0
    return fine(total)


def equals(v, want):
    return v is not None and not isinstance(v, Error) and compare(v, want) == 0


def wanted(c, a):
    v = c.value(a)
    if isinstance(v, Error):
        raise Bad(v)
    return v


def f_vlookup(c, value, where, col):
    want, r, col = wanted(c, value), c.area(where), c.whole(col)
    if not 1 <= col <= r.c2 - r.c1 + 1:
        raise Bad("#REF!")
    for i in range(r.r1, r.r2 + 1):
        if equals(c.values.get((i, r.c1)), want):
            return c.values.get((i, r.c1 + col - 1))
    raise Bad("#N/A")


def f_match(c, value, where):
    want = wanted(c, value)
    for i, v in enumerate(c.cells(c.area(where)), 1):
        if equals(v, want):
            return i
    raise Bad("#N/A")


def f_index(c, where, row, col=None):
    r, i, j = c.area(where), c.whole(row), c.whole(col) if col else 1
    if not (1 <= i <= r.r2 - r.r1 + 1 and 1 <= j <= r.c2 - r.c1 + 1):
        raise Bad("#REF!")
    return c.values.get((r.r1 + i - 1, r.c1 + j - 1))


MANY = 10 ** 6
FUNCTIONS = {
    "SUM": (1, MANY, lambda c, *a: fine(sum(c.numbers(a)))), "MIN": (1, MANY, lambda c, *a: min(c.numbers(a), default=0)), "MAX": (1, MANY, lambda c, *a: max(c.numbers(a), default=0)),
    "AVERAGE": (1, MANY, f_average), "COUNT": (1, MANY, f_count), "COUNTA": (1, MANY, f_counta), "IF": (2, 3, f_if), "IFERROR": (2, 2, f_iferror),
    "AND": (1, MANY, lambda c, *a: all([truth(c.value(x)) for x in a])), "OR": (1, MANY, lambda c, *a: any([truth(c.value(x)) for x in a])), "NOT": (1, 1, lambda c, a: not truth(c.value(a))),
    "ROUND": (1, 2, f_round), "INT": (1, 1, lambda c, a: math.floor(c.num(a))), "ABS": (1, 1, lambda c, a: abs(c.num(a))), "SQRT": (1, 1, f_sqrt), "MOD": (2, 2, f_mod),
    "LEN": (1, 1, lambda c, a: len(c.text(a))), "UPPER": (1, 1, lambda c, a: c.text(a).upper()), "LOWER": (1, 1, lambda c, a: c.text(a).lower()),
    "TRIM": (1, 1, lambda c, a: re.sub(" +", " ", c.text(a).strip(" "))), "LEFT": (1, 2, f_left), "RIGHT": (1, 2, f_right), "MID": (3, 3, f_mid), "FIND": (2, 2, f_find),
    "SUBSTITUTE": (3, 3, f_substitute), "CONCAT": (1, MANY, f_concat), "COUNTIF": (2, 2, f_countif), "SUMIF": (2, 3, f_sumif), "VLOOKUP": (3, 3, f_vlookup), "MATCH": (2, 2, f_match), "INDEX": (2, 3, f_index),
}


def rewrite(formula, move):
    """The formula with every address changed: move(first, second) gets one or two (row, column, $row, $column) and gives them back, or None if nothing is left."""
    try:
        t = tokens(formula[1:])
    except Bad:
        return formula
    out, at, i = [], 0, 0
    while i < len(t):
        kind, text, start = t[i]
        if kind == "cell":
            ends = [text]
            if i + 2 < len(t) and t[i + 1][1] == ":" and t[i + 2][0] == "cell":
                ends.append(t[i + 2][1])
                i += 2
            stop, old = t[i][2] + len(t[i][1]), []
            for e in ends:
                m = ADDRESS.fullmatch(e)
                old.append((int(m[4]), column(m[2]), bool(m[3]), bool(m[1])) if m and inside(int(m[4]), column(m[2])) else None)
            if None not in old:
                new = move(*old)
                if new != tuple(old):
                    out.append(formula[1 + at:1 + start])
                    out.append(":".join(f"{'$' * dc}{letters(c)}{'$' * dr}{r}" for r, c, dr, dc in new) if new else "#REF!")
                    at = stop
        i += 1
    return "=" + "".join(out) + formula[1 + at:]


class Sheet:
    def __init__(self):
        self.have, self.back, self.forth, self.values = {}, [], [], None

    # ---- cells ----

    def put(self, new):
        """Changes these cells ({place: text or None}), and says what was there before."""
        old = {p: self.have.get(p) for p in new}
        for p, text in new.items():
            if text is None:
                self.have.pop(p, None)
            else:
                self.have[p] = text
        self.values = None
        return old

    def change(self, new):
        self.back.append(self.put(new))
        self.forth = []

    def set(self, cell, text):
        self.change({place(cell): text or None})

    def text(self, cell):
        return self.have.get(place(cell), "")

    def value(self, cell):
        p = place(cell)
        if self.values is None:
            self.calculate()
        v = self.values.get(p)
        return str(v) if isinstance(v, Error) else v

    def shown(self, cell):
        return show(self.value(cell))

    def cells(self):
        return [f"{letters(c)}{r}" for r, c in sorted(self.have)]

    def calculate(self):
        self.values, formulas = {}, {}
        for p, text in self.have.items():
            if text.startswith("=") and len(text) > 1:
                try:
                    formulas[p] = Parser(text[1:])
                except Bad as e:
                    self.values[p] = Error(e.code)
            else:
                self.values[p] = typed(text)
        needs = {}
        for p, f in formulas.items():
            needs[p] = []
            for r in f.uses:
                if (r.r2 - r.r1 + 1) * (r.c2 - r.c1 + 1) <= len(formulas):
                    needs[p] += [q for i in range(r.r1, r.r2 + 1) for j in range(r.c1, r.c2 + 1) if (q := (i, j)) in formulas]
                else:
                    needs[p] += [q for q in formulas if r.r1 <= q[0] <= r.r2 and r.c1 <= q[1] <= r.c2]
        calculation = Calculation(self.values)
        for group in circles(needs):
            if len(group) > 1 or group[0] in needs[group[0]]:
                self.values.update({p: Error("#CYCLE!") for p in group})
            else:
                v = calculation.value(formulas[group[0]].tree)
                self.values[group[0]] = 0 if v is None else v

    # ---- more at once ----

    def copy(self, source, target):
        r1, c1, r2, c2 = area(source)
        t1, u1, t2, u2 = area(target)
        starts = [(i, j) for i in range(t1, t2 + 1) for j in range(u1, u2 + 1)] if (r1, c1) == (r2, c2) else [(t1, u1)]
        if (t1, u1) != (t2, u2) and (r1, c1) != (r2, c2):
            raise ValueError("only a single cell can be copied to a range")
        new = {}
        for i0, j0 in starts:
            down, right = i0 - r1, j0 - c1

            def move(*ends):
                moved = tuple((r if dr else r + down, c if dc else c + right, dr, dc) for r, c, dr, dc in ends)
                return moved if all(inside(r, c) for r, c, *_ in moved) else None
            for i in range(r1, r2 + 1):
                for j in range(c1, c2 + 1):
                    text, q = self.have.get((i, j)), (i + down, j + right)
                    if text is None:
                        new[q] = None
                    elif not inside(*q):
                        raise ValueError("that would leave the sheet")
                    else:
                        new[q] = rewrite(text, move) if text.startswith("=") else text
        self.change(new)

    def shift(self, axis, at, count):
        """Inserts (count > 0) or deletes (count < 0) rows (axis 0) or columns (axis 1)."""
        def where(n, first=True):
            if n < at:
                return n
            if count > 0:
                return n + count
            if n >= at - count:
                return n + count
            return None

        def move(*ends):
            new = [[*e] for e in ends]
            if len(ends) == 1:
                new[0][axis] = where(ends[0][axis])
                return (tuple(new[0]),) if new[0][axis] else None
            low, high = (0, 1) if ends[0][axis] <= ends[1][axis] else (1, 0)
            a, b = where(ends[low][axis]), where(ends[high][axis])
            if a is None:
                a = at
            if b is None:
                b = at - 1
            if a > b:
                return None
            new[low][axis], new[high][axis] = a, b
            return tuple(map(tuple, new))
        new = {}
        for p, text in self.have.items():
            q = [*p]
            q[axis] = where(p[axis])
            if q[axis] is None:
                continue
            if not inside(*q):
                raise ValueError("that would leave the sheet")
            new[tuple(q)] = rewrite(text, move) if text.startswith("=") else text
        self.change({p: new.get(p) for p in self.have.keys() | new.keys() if new.get(p) != self.have.get(p)})

    def many(self, count):
        if type(count) is not int or count < 1:
            raise ValueError("the count has to be 1 or more")
        return count

    def insert_rows(self, row, count=1):
        self.shift(0, place(f"A{row}")[0], self.many(count))

    def delete_rows(self, row, count=1):
        self.shift(0, place(f"A{row}")[0], -self.many(count))

    def insert_columns(self, column, count=1):
        self.shift(1, place(f"{column}1")[1], self.many(count))

    def delete_columns(self, column, count=1):
        self.shift(1, place(f"{column}1")[1], -self.many(count))

    def step(self, here, there):
        if not here:
            return False
        there.append(self.put(here.pop()))
        return True

    def undo(self):
        return self.step(self.back, self.forth)

    def redo(self):
        return self.step(self.forth, self.back)

    # ---- in and out ----

    def to_csv(self):
        out = io.StringIO()
        if self.have:
            last = max(c for _, c in self.have)
            w = csv.writer(out, lineterminator="\r\n")
            for r in range(1, max(r for r, _ in self.have) + 1):
                row = [self.shown(f"{letters(c)}{r}") for c in range(1, last + 1)]
                if row == [""]:
                    out.write("\r\n")  # csv would write two quotes
                else:
                    w.writerow(row)
        return out.getvalue()

    @classmethod
    def from_csv(cls, text):
        s = cls()
        for r, row in enumerate(csv.reader(io.StringIO(text, newline="")), 1):
            for c, v in enumerate(row, 1):
                if v:
                    place(f"{letters(c)}{r}")
                    s.have[r, c] = "'" + v if v.startswith("=") else v
        return s

    def save(self):
        return json.dumps([[r, c, t] for (r, c), t in sorted(self.have.items())])

    @classmethod
    def load(cls, text):
        s = cls()
        s.have = {(r, c): t for r, c, t in json.loads(text)}
        return s


def circles(needs):
    """Tarjan's algorithm without recursion: groups of cells that lead to each other, each after everything it needs."""
    number, low, on, stack, out = {}, {}, set(), [], []
    for root in needs:
        if root in number:
            continue
        work = [(root, iter(needs[root]))]
        number[root] = low[root] = len(number)
        stack.append(root)
        on.add(root)
        while work:
            p, rest = work[-1]
            for q in rest:
                if q not in number:
                    number[q] = low[q] = len(number)
                    stack.append(q)
                    on.add(q)
                    work.append((q, iter(needs[q])))
                    break
                if q in on:
                    low[p] = min(low[p], number[q])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[p])
                if low[p] == number[p]:
                    group = []
                    while True:
                        q = stack.pop()
                        on.discard(q)
                        group.append(q)
                        if q == p:
                            break
                    out.append(group)
    return out
