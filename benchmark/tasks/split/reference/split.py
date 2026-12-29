"""One way to do it."""
import re
import sys


class Wrong(Exception):
    pass


def cents(text):
    m = re.fullmatch(r"([0-9]+)(?:\.([0-9]{1,2}))?", text)
    n = int(m[1]) * 100 + int((m[2] or "0").ljust(2, "0")) if m else 0
    if not n:
        raise Wrong(f"{text!r} isn't an amount")
    return n


def read(lines):
    """What everyone gets, in cents, in the order of `people`."""
    have = {}

    def known(name):
        if name not in have:
            raise Wrong(f"nobody is called {name!r}")
        return name

    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if not have:
                m = re.fullmatch(r"people\s+(.*)", line)
                names = [n.strip() for n in m[1].split(",")] if m else []
                if len(names) < 2 or len({*names}) < len(names) or not all(re.fullmatch(r"[^\W_]+", n) for n in names):
                    raise Wrong("this has to be `people` with two or more names")
                have = dict.fromkeys(names, 0)
            elif m := re.fullmatch(r"(\S+)\s+paid\s+(\S+)\s+for\s+([^:]*[^:\s])\s*(?::(.*))?", line):
                who, amount, shares = known(m[1]), cents(m[2]), {}
                for part in m[4].split(",") if m[4] is not None else have:
                    p = re.fullmatch(r"\s*(\S+)(?:\s+([0-9]+))?\s*", part)
                    if not p or p[2] and not int(p[2]) or p[1] in shares:
                        raise Wrong(f"{part.strip()!r} can't share it")
                    shares[known(p[1])] = int(p[2] or 1)
                have[who] += amount
                each = {n: amount * s // sum(shares.values()) for n, s in shares.items()}
                for n in [*each][:amount - sum(each.values())]:
                    each[n] += 1
                for n, x in each.items():
                    have[n] -= x
            elif m := re.fullmatch(r"(\S+)\s+gave\s+(\S+)\s+(\S+)", line):
                a, b, amount = known(m[1]), known(m[2]), cents(m[3])
                have[a] += amount
                have[b] -= amount
            else:
                raise Wrong("this is nothing I know")
        except Wrong as e:
            raise Wrong(f"Line {number}: {e}") from None
    if not have:
        raise Wrong("There are no people in this file.")
    return have


def money(n):
    return f"{n // 100}.{n % 100:02}"


def report(have):
    wide = max(map(len, have))
    out = [f"{n:<{wide}}  {'' if not x else '+' if x > 0 else '-'}{money(abs(x))}" for n, x in have.items()] + [""]
    if not any(have.values()):
        return [*out, "Nobody owes anything."]
    while any(have.values()):
        debtor, creditor = min(have, key=have.get), max(have, key=have.get)
        n = min(-have[debtor], have[creditor])
        have[debtor] += n
        have[creditor] -= n
        out.append(f"{debtor} pays {creditor} {money(n)}")
    return out


if __name__ == "__main__":
    try:
        with open(sys.argv[1], encoding="utf-8") as f:
            print("\n".join(report(read(f))))
    except (Wrong, OSError, ValueError, IndexError) as e:
        sys.exit(str(e).splitlines()[0])
