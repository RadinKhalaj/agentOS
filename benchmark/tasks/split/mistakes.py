"""Single mistakes to put into the reference solution, one at a time: the hidden tests have to notice each of them. `bench.py mistakes` tries them all.

(file, what's there, what to put in its place), and for those that nobody has to notice, why.
"""
CHANGES = [
    ('split.py', 'for n in [*each][:amount - sum(each.values())]:\n                    each[n] += 1',
     'pass'),
    ('split.py', 'for n in [*each][:amount - sum(each.values())]:',
     'for n in sorted(each)[:amount - sum(each.values())]:'),
    ('split.py', 'amount * s // sum(shares.values())',
     'round(amount * s / sum(shares.values()))'),
    ('split.py', 'int(p[2] or 1)',
     '1'),
    ('split.py', 'have[a] += amount\n                have[b] -= amount',
     'have[a] -= amount\n                have[b] += amount'),
    ('split.py', 'enumerate(lines, 1)',
     'enumerate((x for x in lines if x.strip()), 1)'),
    ('split.py', 'min(have, key=have.get), max(have, key=have.get)',
     'min(reversed(have), key=have.get), max(have, key=have.get)'),
    ('split.py', 'min(have, key=have.get), max(have, key=have.get)',
     'next(n for n in have if have[n] < 0), next(n for n in have if have[n] > 0)'),
    ('split.py', '{n:<{wide}}',
     '{n}'),
    ('split.py', '[^\\W_]+',
     '.+'),
    ('split.py', 'or p[1] in shares',
     ''),
    ('split.py', 'or p[2] and not int(p[2])',
     ''),
    ('split.py', '    if not n:\n',
     '    if not m:\n'),
    ('split.py', '{1,2}',
     '+'),
]
