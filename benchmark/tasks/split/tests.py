"""Hidden tests for a small practice task. Each one says which sentences of SPEC.md it is about."""
from hidden import same, true

ABOUT = "A small command that settles shared expenses"
PRACTICE = True


def split(t, *lines, code=0):
    (t.tmp / "trip.txt").write_text("\n".join(lines) + "\n", "utf-8")
    r = t.run("split.py", t.tmp / "trip.txt")
    same(r.code, code, f"exit code ({r.err.strip()[-100:]})")
    return r


def prints(t, lines, want):
    same([x.rstrip() for x in split(t, *lines).out.rstrip("\n").split("\n")], want)


def wrong(t, number, *lines):
    r = split(t, *lines, code=1)
    same(r.out, "", "stdout")
    true(r.err.startswith(f"Line {number}: ") and len(r.err.strip().splitlines()) == 1, f"stderr is {r.err.strip()!r} for {lines[number - 1]!r}")


def test_the_example(t):
    """First comes a line for everyone in the order of `people`"""
    prints(t, ["# a weekend in Rome", "people Ada, Bob, Cy", "Ada paid 30.00 for dinner", "Bob paid 12 for the taxi: Ada, Bob", "Cy paid 10.50 for drinks: Ada 2, Bob", "Bob gave Ada 5"],
           ["Ada  +2.00", "Bob  -2.50", "Cy   +0.50", "", "Bob pays Ada 2.00", "Bob pays Cy 0.50"])


def test_nothing_was_paid(t):
    """If nobody owes anything, it's `Nobody owes anything.` instead of the payments."""
    prints(t, ["people Ada, Bob"], ["Ada  0.00", "Bob  0.00", "", "Nobody owes anything."])


def test_it_comes_out_even(t):
    """If it's nothing, that's `0.00`."""
    prints(t, ["people Ada, Bob, Cy", "Ada paid 10 for tea: Ada, Bob", "Bob gave Ada 5"], ["Ada  0.00", "Bob  0.00", "Cy   0.00", "", "Nobody owes anything."])


def test_cents_that_are_left(t):
    """The cents that are left go one by one to those who share it, in the order in which they are listed for this payment"""
    prints(t, ["people Ada, Bob, Cy", "Ada paid 0.05 for gum", "Ada paid 0.05 for gum: Cy, Bob, Ada"], ["Ada  +0.07", "Bob  -0.04", "Cy   -0.03", "", "Bob pays Ada 0.04", "Cy pays Ada 0.03"])


def test_shares(t):
    """with `Ada 2, Bob`, Ada takes two thirds"""
    prints(t, ["people Ada, Bob, Cy", "Cy paid 9 for bread: Ada 2, Bob"], ["Ada  -6.00", "Bob  -3.00", "Cy   +9.00", "", "Ada pays Cy 6.00", "Bob pays Cy 3.00"])


def test_uneven_shares(t):
    """everyone's share is rounded down first"""
    prints(t, ["people Ada, Bob, Cy", "Cy paid 1 for bread: Bob 3, Ada 3, Cy"], ["Ada  -0.43", "Bob  -0.43", "Cy   +0.86", "", "Ada pays Cy 0.43", "Bob pays Cy 0.43"])


def test_who_pays_whom(t):
    """again and again, the one who owes the most pays the one who gets the most, as much as possible"""
    prints(t, ["people A, B, C, D", "B paid 70 for x: D", "A paid 30 for x: C", "A paid 10 for x: C"], ["A  +40.00", "B  +70.00", "C  -40.00", "D  -70.00", "", "D pays B 70.00", "C pays A 40.00"])
    prints(t, ["people A, B, C, D", "A paid 50 for x: C", "B paid 50 for x: C 1, D 1"], ["A  +50.00", "B  +50.00", "C  -75.00", "D  -25.00", "", "C pays A 50.00", "C pays B 25.00", "D pays B 25.00"])


def test_the_first_of_several(t):
    """If it's the same for several, it's the first of them in the order of `people`."""
    prints(t, ["people A, B, C, D", "D paid 10 for x: B", "C paid 10 for x: A"], ["A  -10.00", "B  -10.00", "C  +10.00", "D  +10.00", "", "A pays C 10.00", "B pays D 10.00"])


def test_long_names(t):
    """the name, filled up with spaces to the length of the longest one, two spaces"""
    prints(t, ["people Jo, Maximilian, Zoë7", "Jo gave Zoë7 1234.5"], ["Jo          +1234.50", "Maximilian  0.00", "Zoë7        -1234.50", "", "Zoë7 pays Jo 1234.50"])


def test_spaces_and_comments(t):
    """Spaces around a line, and around a comma or a colon, make no difference."""
    prints(t, ["", "   # hello", "  people Ada ,Bob  ", "", " Ada paid 10 for a big: Bob  ", "Bob paid 4 for x :Ada,Bob"], ["Ada  +8.00", "Bob  -8.00", "", "Bob pays Ada 8.00"])


def test_amounts(t):
    """An amount is a number above 0 with at most two digits after the point"""
    prints(t, ["people A, B", "A gave B 12", "A gave B 10.5", "A gave B 0.01"], ["A  +22.51", "B  -22.51", "", "B pays A 22.51"])
    for x in ("0", "0.00", "-5", "1.234", "1,50", "five", "1.", ".5", "1e3"):
        wrong(t, 2, "people A, B", f"A gave B {x}")


def test_lines_that_are_wrong(t):
    """For a wrong line in the file, it begins with `Line 3: `, where the first line of the file is 1 and all lines count."""
    wrong(t, 3, "# hello", "people A, B", "A lent B 5", "nonsense")
    for line in ("A paid 5", "A paid 5 for", "A paid for x", "A paid 5 for x:", "A paid 5 for x: A,", "A paid 5 for x: A, A", "A paid 5 for x: A 0", "A paid 5 for x: A -1", "A paid 5 for x: A 1.5", "A gave B", "people A, B"):
        wrong(t, 4, "people A, B", "", "A gave B 5", line)


def test_names_nobody_has(t):
    """a name isn't one of `people`"""
    for line in ("C paid 5 for x", "A paid 5 for x: A, C", "C gave A 5", "A gave C 5", "a gave B 5"):
        wrong(t, 2, "people A, B", line)


def test_people(t):
    """There are 2 or more people. A name has letters and digits, and no two are the same."""
    for line in ("people A", "people", "people A, A", "people A, B!", "people A,, B", "people Ada L, Bob", "A gave B 5"):
        wrong(t, 1, line)


def test_files_that_cannot_be_read(t):
    """or a file can't be read, nothing is printed to stdout, and the exit code is 1"""
    r = t.run("split.py", t.tmp / "nothing.txt")
    same((r.code, r.out, len(r.err.strip().splitlines())), (1, "", 1))


def test_big_trips(t):
    """Everything is counted in whole cents."""
    people = [f"P{i}" for i in range(7)]
    lines = [f"people {', '.join(people)}"] + [f"P{i % 7} paid {i * 1.01:.2f} for x" for i in range(1, 200)]
    out = split(t, *lines).out.split("\n")
    total = sum(int(x.split()[1].replace(".", "")) for x in out[:7])
    same(total, 0, "the sum of what everyone gets and owes")
