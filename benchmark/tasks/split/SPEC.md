# Who owes whom

A command for trips with friends. `python3 split.py FILE` reads what everyone has paid, and prints who has to give how much to whom.

## The file

    # a weekend in Rome
    people Ada, Bob, Cy
    Ada paid 30.00 for dinner
    Bob paid 12 for the taxi: Ada, Bob
    Cy paid 10.50 for drinks: Ada 2, Bob
    Bob gave Ada 5

- Empty lines and those that begin with `#` don't count. Spaces around a line, and around a comma or a colon, make no difference.
- `people` with names and commas between them has to be the first line that counts. There are 2 or more people. A name has letters and digits, and no two are the same.
- `NAME paid AMOUNT for WHAT` is for everyone, and `NAME paid AMOUNT for WHAT: NAME, NAME, …` only for these. Whoever has paid doesn't have to be one of them.
- A number behind a name is how many shares they take: with `Ada 2, Bob`, Ada takes two thirds. Without a number it's 1.
- `NAME gave NAME AMOUNT` is money that went from one to the other.
- An amount is a number above 0 with at most two digits after the point: `12`, `10.5` and `10.50` are fine.

## Sharing

Everything is counted in whole cents. If an amount can't be shared evenly, everyone's share is rounded down first. The cents that are left go one by one to those who share it, in the order in which they
are listed for this payment, or in the order of `people` if it's for everyone.

## What it prints

    Ada  +2.00
    Bob  -2.50
    Cy   +0.50

    Bob pays Ada 2.00
    Bob pays Cy 0.50

- First comes a line for everyone in the order of `people`: the name, filled up with spaces to the length of the longest one, two spaces, and what they get (`+`) or owe (`-`), with two digits
  after the point. If it's nothing, that's `0.00`.
- Then come an empty line and the payments that settle everything: again and again, the one who owes the most pays the one who gets the most, as much as possible. If it's the same for
  several, it's the first of them in the order of `people`. The payments are printed in this order.
- If nobody owes anything, it's `Nobody owes anything.` instead of the payments.

## If something is wrong

If a line isn't as described, a name isn't one of `people`, or a file can't be read, nothing is printed to stdout, and the exit code is 1. On stderr there is one line. For a wrong line in the file, it begins with
`Line 3: `, where the first line of the file is 1 and all lines count. If several are wrong, it's the first one.
