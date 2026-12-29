"""Hidden tests for the spreadsheet engine. Each one says which sentences of SPEC.md it is about."""
import csv
import io
import time

from hidden import Wrong, same, true

ABOUT = "Spreadsheet engine with formulas, functions and undo"
MODULE = "sheet"
SECONDS = 40


def cases():
    return [{"name": n.removeprefix("test_")} for n in globals() if n.startswith("test_")]


def one(module, case):
    globals()[f"test_{case['name']}"](module.Sheet)


def filled(Sheet, **cells):
    s = Sheet()
    for a, text in cells.items():
        s.set(a, text)
    return s


def worth(s, *formulas):
    """Each of these (formula, value) in a cell far away from the rest."""
    for f, want in formulas:
        s.set("ZZ999", f)
        same(s.value("ZZ999"), want, f)


def fails(what, *calls):
    for f in calls:
        try:
            f()
        except ValueError:
            continue
        raise Wrong(f"{what}: no ValueError")


def rows(s, last="C"):
    """What's typed, as rows from column A to `last`."""
    have = [c for c in s.cells()]
    most = max((int("".join(filter(str.isdigit, c))) for c in have), default=0)
    return [[s.text(f"{chr(c)}{r}") for c in range(65, ord(last) + 1)] for r in range(1, most + 1)]


# ---- what's in a cell ----

def test_the_example(Sheet):
    """The part of a spreadsheet program that calculates, without a window."""
    s = filled(Sheet, A1="12", A2="=A1*2")
    same(s.value("A2"), 24)
    s.set("A1", "5")
    same(s.value("A2"), 10, "after A1 has changed")


def test_numbers_that_are_typed(Sheet):
    """a number if it looks like `12`, `-3.5`, `.5` or `1e3`, or like one of these with a `%` at the end: `12%` is 0.12. Spaces around it don't matter"""
    s = Sheet()
    for text, want in (("12", 12), ("-3.5", -3.5), (".5", 0.5), ("1e3", 1000), ("-2.5e-1", -0.25), ("12%", 0.12), ("-50%", -0.5), ("  7 ", 7), ("007", 7), ("0", 0)):
        s.set("A1", text)
        got = s.value("A1")
        true(not isinstance(got, (str, bool)) and got is not None and abs(got - want) < 1e-12, f"{text!r} is {got!r} instead of {want!r}")
        same(s.text("A1"), text, "the text")


def test_what_is_text(Sheet):
    """and otherwise text"""
    s = Sheet()
    for text in ("hello", " two words ", "12 apples", "1.2.3", "nan", "inf", "Infinity", "1_000", "0x1F", "--5", "%", "truely", "=", "A1", "e3", "Größe 🎸"):
        s.set("A1", text)
        same((s.value("A1"), s.shown("A1"), s.text("A1")), (text, text, text))


def test_truth_values(Sheet):
    """`TRUE` or `FALSE`, in upper or lower case"""
    s = Sheet()
    for text, want in (("TRUE", True), ("true", True), ("False", False), ("FALSE", False)):
        s.set("A1", text)
        same((s.value("A1"), s.shown("A1")), (want, str(want).upper()), text)


def test_text_that_looks_like_something_else(Sheet):
    """text without its first character if it begins with `'`. So `'12` is the text `12`"""
    s = Sheet()
    for text, want in (("'12", "12"), ("'=1+1", "=1+1"), ("'TRUE", "TRUE"), ("''x", "'x"), ("' ", " ")):
        s.set("A1", text)
        same((s.value("A1"), s.shown("A1"), s.text("A1")), (want, want, text))


def test_empty_cells(Sheet):
    """nothing if it's `""`: that empties the cell"""
    s = filled(Sheet, A1="12", B2="x")
    same((s.value("C3"), s.text("C3"), s.shown("C3")), (None, "", ""))
    s.set("A1", "")
    same((s.value("A1"), s.text("A1"), s.shown("A1"), s.cells()), (None, "", "", ["B2"]))


def test_addresses(Sheet):
    """A sheet goes from `A1` to `ZZ9999`. In addresses, upper and lower case make no difference."""
    s = filled(Sheet, a1="1", ZZ9999="2", aB12="3")
    same([s.value(a) for a in ("A1", "zz9999", "AB12", "Ab12")], [1, 2, 3, 3])
    s.set("B1", "=a1+zZ9999")
    same(s.value("B1"), 3)


def test_addresses_that_do_not_exist(Sheet):
    """A method that gets an address outside of the sheet, or something that isn't an address, raises a `ValueError` and changes nothing."""
    s = filled(Sheet, A1="1")
    for a in ("A0", "A10000", "AAA1", "A", "1", "", "A-1", "A1:B2", "1A", "A 1"):
        fails(a, lambda: s.set(a, "5"), lambda: s.value(a), lambda: s.text(a), lambda: s.shown(a), lambda: s.copy(a if ":" not in a else "A0:B2", "B1"), lambda: s.copy("A1", a if ":" not in a else "A1:B0"))
    same(s.cells(), ["A1"], "cells")


def test_how_numbers_are_shown(Sheet):
    """whole numbers with all their digits, and other numbers rounded to 10 significant digits"""
    s = Sheet()
    for f, want in (("1000", "1000"), ("=0.1+0.2", "0.3"), ("=1/3", "0.3333333333"), ("=2/3", "0.6666666667"), ("=-1/100000", "-0.00001"), ("1.50", "1.5"), ("=123456789*1000", "123456789000"), ("12345678901", "12345678901"),
                    ("=1234567+0.891234567", "1234567.891"), ("1e15", "1000000000000000"), ("=0-0", "0"), ("=1/3*3", "1"), ("0.000012345678912345", "0.00001234567891"), ("=5%", "0.05"), ("-7", "-7"), ("=6/2", "3"), ("=99999.99999999", "100000")):
        s.set("A1", f)
        same(s.shown("A1"), want, f)


# ---- formulas ----

def test_the_order_of_operators(Sheet):
    """operators, from those that bind the tightest to the loosest"""
    worth(Sheet(), ("=1+2*3", 7), ("=(1+2)*3", 9), ("=2*3^2", 18), ("=10-4-3", 3), ("=24/4/2", 3), ("=1+2&3+4", "37"), ("=1&2=12", False), ('=1&2="12"', True), ("=2+3>4", True), ("=50%*4", 2), ("=2^50%*2^50%=2", True), ("=1-2+3", 2), ("=2*-3", -6), ("=1<2=TRUE", True))


def test_powers_and_signs(Sheet):
    """So `=-2^2` is 4 and `=2^3^2` is 64."""
    worth(Sheet(), ("=-2^2", 4), ("=2^3^2", 64), ("=0-2^2", -4), ("=2^-1", 0.5), ("=--3", 3), ("=-+-3", 3), ("=+5", 5), ("=-50%", -0.5), ("=(-2)^3", -8), ("=3--2", 5))


def test_spaces_and_case(Sheet):
    """Spaces between the parts don't matter, and neither do upper and lower case in the names of functions."""
    s = filled(Sheet, A1="4", A2="6")
    worth(s, ("=  A1  +  A2 ", 10), ("=sum( A1 , a2 )", 10), ("=Sum(a1:A2)", 10), ("=if( true ,\"a  b\", 2)", "a  b"), ("= ( 1 + 2 ) * 3", 9), ("=A1 <= A2", True))


def test_texts_in_formulas(Sheet):
    """texts in double quotes (`""` stands for one quote in it)"""
    worth(Sheet(), ('="a b"', "a b"), ('="say ""hi"""', 'say "hi"'), ('=""', ""), ('=""""', '"'), ('="1+1"&"=2"', "1+1=2"), ('="A1"', "A1"), ('="x,y)"&"("', "x,y)("))


def test_numbers_in_formulas(Sheet):
    """A formula has numbers (`2`, `.5`, `1.5e3`)"""
    worth(Sheet(), ("=2", 2), ("=.5", 0.5), ("=1.5e3", 1500), ("=1E-2", 0.01), ("=2.0", 2), ("=1e3+1", 1001))


def test_empty_cells_in_calculations(Sheet):
    """In a calculation, an empty cell counts as 0"""
    worth(filled(Sheet, A1="5"), ("=A1+B7", 5), ("=B7*3", 0), ("=A1/B7", "#DIV/0!"), ("=-B7", 0), ('=B7&"x"', "x"), ("=B7", 0), ("=IF(TRUE,B7,1)", 0))


def test_truth_values_and_texts_in_calculations(Sheet):
    """`TRUE` as 1, `FALSE` as 0, and a text as the number it would be if it were typed. If it wouldn't be one, that's `#VALUE!`."""
    s = filled(Sheet, A1="'12", A2="true", A3="apple")
    worth(s, ("=A1+1", 13), ("=A2+1", 2), ("=FALSE*5", 0), ('="3"*"4"', 12), ('="50%"+0', 0.5), ('=" 7 "+1', 8), ("=A3+1", "#VALUE!"), ('=""+1', "#VALUE!"), ('="1 2"+1', "#VALUE!"), ('=-"x"', "#VALUE!"), ('="nan"+1', "#VALUE!"))


def test_joining(Sheet):
    """`&` takes numbers and truth values as they're shown, and an empty cell as `""`."""
    s = filled(Sheet, A1="1.50", A2="=1/3", A3="true")
    worth(s, ('=A1&"x"', "1.5x"), ('=A2&""', "0.3333333333"), ('=A3&"!"', "TRUE!"), ('="<"&B9&">"', "<>"), ("=1&2", "12"), ('=6/2&""', "3"))


def test_comparing_texts(Sheet):
    """Texts are compared by the alphabet, without upper and lower case."""
    worth(Sheet(), ('="Apple"="aPPLE"', True), ('="a"<"B"', True), ('="b">"A"', True), ('="a"<>"b"', True), ('="abc"<"abd"', True), ('="ab"<"abc"', True), ('="a">="A"', True))


def test_comparing_different_kinds(Sheet):
    """Different kinds are never equal: numbers are smaller than texts, and texts are smaller than truth values."""
    worth(Sheet(), ('=1="1"', False), ('=1<>"1"', True), ('=999<"a"', True), ('="zzz"<FALSE', True), ("=5<FALSE", True), ("=1=TRUE", False), ("=0=FALSE", False), ("=FALSE<TRUE", True), ('="TRUE"=TRUE', False))


def test_comparing_empty_cells(Sheet):
    """An empty cell counts as 0, `""` or `FALSE`, whatever fits the other side."""
    worth(filled(Sheet, A1="x"), ("=B1=0", True), ('=B1=""', True), ("=B1=FALSE", True), ("=B1<1", True), ('=B1<"a"', True), ("=B1<TRUE", True), ("=B1>-1", True), ("=B1=B2", True), ("=B1=A1", False), ("=0=B1", True))


def test_numbers_that_look_the_same(Sheet):
    """Numbers that are shown the same are equal, so `=0.1+0.2=0.3` is `TRUE`."""
    worth(Sheet(), ("=0.1+0.2=0.3", True), ("=0.1+0.2<>0.3", False), ("=0.1+0.2>0.3", False), ("=0.1+0.2<=0.3", True), ("=1/3=0.3333333333", True), ("=1/3=0.333333333", False), ("=1.1*1.1=1.21", True))


def test_errors_go_on(Sheet):
    """If a part of a calculation or an argument is an error, so is the result. If there are several, it's the first one from the left."""
    s = filled(Sheet, A1="=1/0", A2="=A1+1", A3='="x"*1')
    worth(s, ("=A2", "#DIV/0!"), ("=A1+A3", "#DIV/0!"), ("=A3+A1", "#VALUE!"), ('=A3&"x"', "#VALUE!"), ("=A1=A1", "#DIV/0!"), ("=ABS(A3)", "#VALUE!"), ("=-A1", "#DIV/0!"), ('=1+("x"+A1)', "#DIV/0!"), ("=ROUND(A3,A1)", "#VALUE!"), ("=SUM(1,A1:A3)", "#DIV/0!"))


def test_every_error(Sheet):
    """The errors are `#DIV/0!` (divided by zero), `#VALUE!` (the wrong kind of value)"""
    worth(Sheet(), ("=1/0", "#DIV/0!"), ("=0/0", "#DIV/0!"), ("=0^-1", "#DIV/0!"), ('="a"-1', "#VALUE!"), ("=A0", "#REF!"), ("=A10000+1", "#REF!"), ("=AAA1", "#REF!"), ("=SUM(A1:A10000)", "#REF!"), ("=foo", "#NAME?"), ("=FOO(1)", "#NAME?"), ("=SUM(x)", "#NAME?"),
          ("=SQRT(-1)", "#NUM!"), ("=(-8)^(1/3)", "#NUM!"), ("=10^400", "#NUM!"), ("=1e300*1e300", "#NUM!"))


def test_formulas_that_are_not_proper(Sheet):
    """`#ERROR!` (it isn't a proper formula, or a function has too few or too many arguments)"""
    s = Sheet()
    worth(s, *((f, "#ERROR!") for f in ("=1+", "=(1", "=1)", "=*2", "=1 2", '="a', "=SUM(1,)", "=SUM(1", "=IF()", "=IF(1)", "=IF(1,2,3,4)", "=NOT()", "=NOT(1,2)", "=ROUND(1,2,3)", "=A1:", "=1..2", "=A1:B2", "=$", "=,")))
    same((s.text("ZZ999"), s.shown("ZZ999")), ("=,", "#ERROR!"), "what was typed is still there")


# ---- functions ----

def test_sums(Sheet):
    """In ranges and single cells, only numbers count, and everything else but errors is skipped. Values that are given directly count as in a calculation."""
    s = filled(Sheet, A1="1", A2="2", A3="'3", A4="x", A5="TRUE", B1="10", B2="=A1+A2")
    worth(s, ("=SUM(A1:A5)", 3), ("=SUM(A1:B2)", 16), ("=SUM(A3)", 0), ('=SUM("3",TRUE,A1)', 5), ("=SUM(A1:A2,B1,5)", 18), ('=SUM(1,"x")', "#VALUE!"), ("=SUM(B2:A1)", 16), ("=SUM(C1:D9)", 0), ("=SUM(A5+0)", 1))


def test_smallest_largest_and_average(Sheet):
    """`SUM`, `MIN` and `MAX` give 0 if there are no numbers, `AVERAGE` gives `#DIV/0!`."""
    s = filled(Sheet, A1="4", A2="-2", A3="x", A5="7")
    worth(s, ("=MIN(A1:A5)", -2), ("=MAX(A1:A5)", 7), ("=AVERAGE(A1:A5)", 3), ("=MAX(-5,-3)", -3), ("=MIN(A1:A2,-9)", -9), ("=MIN(C1:C9)", 0), ("=MAX(A3)", 0), ("=AVERAGE(A3:A4)", "#DIV/0!"), ("=AVERAGE(1,2)", 1.5))


def test_counting(Sheet):
    """Errors in cells don't stop them: `COUNT` skips them and `COUNTA` counts them."""
    s = filled(Sheet, A1="1", A2="x", A3="TRUE", A4="=1/0", A6='=""', A7="2.5")
    worth(s, ("=COUNT(A1:A9)", 2), ("=COUNTA(A1:A9)", 6), ("=COUNT(B1:B9)", 0), ("=COUNTA(B1:B9)", 0), ("=COUNT(A1,A7,A2)", 2))


def test_if(Sheet):
    """Without the third one it's `FALSE`. An error in the one that isn't used doesn't matter."""
    s = filled(Sheet, A1="5", A2="=1/0")
    worth(s, ('=IF(A1>3,"big","small")', "big"), ('=IF(A1>9,"big","small")', "small"), ("=IF(FALSE,1)", False), ("=IF(TRUE,1,A2)", 1), ("=IF(FALSE,1/0,2)", 2), ("=IF(A2,1,2)", "#DIV/0!"), ("=IF(TRUE,A2,2)", "#DIV/0!"), ('=IF(A1=5,IF(A1>4,"a","b"),"c")', "a"))


def test_conditions(Sheet):
    """A number is true unless it's 0, an empty cell is false, the texts `TRUE` and `FALSE` are what they say, and any other text is `#VALUE!`."""
    worth(Sheet(), ("=IF(0,1,2)", 2), ("=IF(-0.5,1,2)", 1), ("=IF(B1,1,2)", 2), ('=IF("true",1,2)', 1), ('=IF("False",1,2)', 2), ('=IF("yes",1,2)', "#VALUE!"), ("=NOT(0)", True), ("=NOT(B1)", True), ("=NOT(3)", False), ('=NOT("x")', "#VALUE!"),
          ("=AND(TRUE,1,3>2)", True), ("=AND(TRUE,0)", False), ("=OR(FALSE,0,B1)", False), ('=OR(FALSE,"TRUE")', True), ("=AND(1)", True))


def test_iferror(Sheet):
    """`IFERROR(value, instead)`: the value, unless it's an error"""
    s = filled(Sheet, A1="=1/0", A2="7")
    worth(s, ("=IFERROR(A1,0)", 0), ("=IFERROR(A2,0)", 7), ('=IFERROR(A2/0,"none")', "none"), ("=IFERROR(A2,A1)", 7), ("=IFERROR(A1,A1)", "#DIV/0!"), ("=IFERROR(foo,1)", 1), ("=1+IFERROR(1/0,2)", 3))


def test_rounding(Sheet):
    """halves go away from zero, as they do on paper: `ROUND(2.5, 0)` is 3, `ROUND(-2.5, 0)` is -3, and `ROUND(1.005, 2)` is 1.01"""
    worth(Sheet(), ("=ROUND(2.5, 0)", 3), ("=ROUND(-2.5, 0)", -3), ("=ROUND(1.005, 2)", 1.01), ("=ROUND(0.5)", 1), ("=ROUND(2.675,2)", 2.68), ("=ROUND(1250,-2)", 1300), ("=ROUND(1249,-2)", 1200), ("=ROUND(49,-2)", 0), ("=ROUND(-1.45,1)", -1.5), ("=ROUND(3.14159,3)", 3.142), ("=ROUND(7,2)", 7))


def test_other_numbers(Sheet):
    """`INT(number)`: the next whole number downwards, so `INT(-1.5)` is -2"""
    worth(Sheet(), ("=INT(-1.5)", -2), ("=INT(1.9)", 1), ("=INT(3)", 3), ("=ABS(-4)", 4), ('=ABS("-4")', 4), ("=SQRT(9)", 3), ("=SQRT(0)", 0), ("=MOD(7,3)", 1), ("=MOD(-7,3)", 2), ("=MOD(7,-3)", -2), ("=MOD(5.5,2)", 1.5), ("=MOD(1,0)", "#DIV/0!"))


def test_texts(Sheet):
    """`TRIM(text)`, which removes spaces around it and leaves one where several are in a row"""
    s = filled(Sheet, A1="  many   spaces here ", A2="Größe", A3="12.50")
    worth(s, ("=TRIM(A1)", "many spaces here"), ("=LEN(A2)", 5), ("=LEN(A3)", 4), ("=LEN(B9)", 0), ("=LEN(TRUE)", 4), ('=UPPER("abc1")', "ABC1"), ("=LOWER(A2)", "größe"), ('=SUBSTITUTE("a-b-c","-","+")', "a+b+c"), ('=SUBSTITUTE("aaa","aa","b")', "ba"), ('=SUBSTITUTE("Aa","a","")', "A"))


def test_parts_of_texts(Sheet):
    """If there are fewer characters, it's those. A negative count or a start below 1 is `#VALUE!`"""
    worth(Sheet(), ('=LEFT("hello",2)', "he"), ('=LEFT("hello")', "h"), ('=LEFT("hi",9)', "hi"), ('=LEFT("hi",0)', ""), ('=LEFT("hi",-1)', "#VALUE!"), ('=RIGHT("hello",2)', "lo"), ('=RIGHT("hello")', "o"), ('=RIGHT("hi",0)', ""), ('=RIGHT("hi",9)', "hi"),
          ('=RIGHT("hi",-1)', "#VALUE!"), ('=MID("hello",2,3)', "ell"), ('=MID("hello",4,9)', "lo"), ('=MID("hello",9,2)', ""), ('=MID("hello",0,2)', "#VALUE!"), ('=MID("hello",1,-1)', "#VALUE!"), ("=LEFT(1234,2)", "12"), ("=LEFT(1234,2)+1", 13))


def test_find(Sheet):
    """where the part begins for the first time, with upper and lower case being different, or `#VALUE!` if it isn't in there"""
    worth(Sheet(), ('=FIND("l","hello")', 3), ('=FIND("H","hHh")', 2), ('=FIND("x","hello")', "#VALUE!"), ('=FIND("lo","hello")', 4), ("=FIND(3,12345)", 3), ('=IFERROR(FIND("H","hello"),0)', 0))


def test_concat(Sheet):
    """`CONCAT(…)`: joins values and all cells of ranges, row by row"""
    s = filled(Sheet, A1="a", B1="1.50", A2="TRUE", B3="z")
    worth(s, ("=CONCAT(A1:B3)", "a1.5TRUEz"), ('=CONCAT("x",A1,1/4)', "xa0.25"), ("=CONCAT(C1:C3)", ""), ("=CONCAT(A1:A2,1/0)", "#DIV/0!"))


def test_countif(Sheet):
    """The condition is a value that they equal, or a text with an operator in front, like `">5"`, `"<>x"` or `"<="&B1`."""
    s = filled(Sheet, A1="1", A2="5", A3="10", A4="x", A5="X", A6="'5", A7="TRUE", B1="5")
    worth(s, ('=COUNTIF(A1:A7,">5")', 1), ('=COUNTIF(A1:A7,">=5")', 2), ('=COUNTIF(A1:A7,"<="&B1)', 2), ("=COUNTIF(A1:A7,5)", 1), ('=COUNTIF(A1:A7,"5")', 1), ('=COUNTIF(A1:A7,"=5")', 1), ('=COUNTIF(A1:A7,"x")', 2), ('=COUNTIF(A1:A7,"<>x")', 5), ("=COUNTIF(A1:A7,TRUE)", 1), ("=COUNTIF(A1:A7,B1)", 1),
          ('=COUNTIF(A1:A7,"<10%")', 0))


def test_what_fits_a_condition(Sheet):
    """For `<`, `<=`, `>` and `>=`, only cells of the same kind can fit, so a text never fits `">5"`. Empty cells only fit `<>`, and cells with errors fit nothing."""
    s = filled(Sheet, A1="0", A3="x", A4="=1/0", A5="b", A6="FALSE")
    worth(s, ('=COUNTIF(A1:A9,">-1")', 1), ('=COUNTIF(A1:A9,"<=0")', 1), ("=COUNTIF(A1:A9,0)", 1), ('=COUNTIF(A1:A9,"<>0")', 7), ('=COUNTIF(A1:A9,">a")', 2), ('=COUNTIF(A1:A9,"<c")', 1), ('=COUNTIF(A1:A9,"FALSE")', 1))


def test_patterns_in_conditions(Sheet):
    """In a text after `=`, `<>` or nothing, `*` stands for any characters, also none, and `?` for one"""
    s = filled(Sheet, A1="apple", A2="Apricot", A3="banana", A4="ape", A5="12", A6="a.c", A7="abc")
    worth(s, ('=COUNTIF(A1:A7,"ap*")', 3), ('=COUNTIF(A1:A7,"a?e")', 1), ('=COUNTIF(A1:A7,"*an*")', 1), ('=COUNTIF(A1:A7,"=*e")', 2), ('=COUNTIF(A1:A7,"<>a*")', 2), ('=COUNTIF(A1:A7,"apple*")', 1), ('=COUNTIF(A1:A7,"a.c")', 1), ('=COUNTIF(A1:A7,"a.*")', 1), ('=COUNTIF(A1:A7,"*")', 6))


def test_sumif(Sheet):
    """the sum of the numbers in `sums` whose cell at the same place in `range` fits, or of `range` itself without the third one"""
    s = filled(Sheet, A1="food", A2="fun", A3="Food", A4="rent", B1="10", B2="20", B3="5", B4="x", C2="7")
    worth(s, ('=SUMIF(A1:A4,"food",B1:B4)', 15), ('=SUMIF(A1:A4,"f*",B1:B4)', 35), ('=SUMIF(A1:A4,"rent",B1:B4)', 0), ('=SUMIF(B1:B4,">5")', 30), ('=SUMIF(A1:A4,"none",B1:B4)', 0), ('=SUMIF(B1:B4,"<>20",C1:C4)', 0), ('=SUMIF(B1:B4,20,C1:C4)', 7))


def test_vlookup(Sheet):
    """finds the first row of the range whose first cell equals the value, and gives the cell in that column of the range, the first being 1"""
    s = filled(Sheet, B2="tea", C2="2.5", D2="hot", B3="Juice", C3="3", B4="tea", C4="9", B5="7", C5="seven")
    worth(s, ('=VLOOKUP("tea",B2:D5,2)', 2.5), ('=VLOOKUP("TEA",B2:D5,3)', "hot"), ('=VLOOKUP("juice",B2:D5,1)', "Juice"), ("=VLOOKUP(7,B2:D5,2)", "seven"), ('=VLOOKUP("7",B2:D5,2)', "#N/A"), ('=VLOOKUP("milk",B2:D5,2)', "#N/A"), ('=VLOOKUP("tea",B2:D5,4)', "#REF!"), ('=VLOOKUP("tea",B2:D5,0)', "#REF!"),
          ('=VLOOKUP("juice",B2:D5,3)', 0), ('=VLOOKUP("te",B2:D5,2)', "#N/A"))


def test_match_and_index(Sheet):
    """at which place of a range with one row or one column the value is for the first time, the first being 1, or `#N/A`"""
    s = filled(Sheet, A1="x", B1="y", C1="z", A2="1", B2="2", C2="3", A3="4", B3="5", C3="6")
    worth(s, ('=MATCH("Y",A1:C1)', 2), ("=MATCH(4,A1:A3)", 3), ("=MATCH(9,A1:A3)", "#N/A"), ("=INDEX(A2:C3,2,3)", 6), ("=INDEX(A2:C3,2)", 4), ("=INDEX(A2:C3,3,1)", "#REF!"), ("=INDEX(A2:C3,1,4)", "#REF!"), ("=INDEX(A2:C3,0,1)", "#REF!"), ('=INDEX(A2:C3,2,MATCH("z",A1:C1))', 6), ("=INDEX(A5:B6,1,1)", 0))


# ---- circles and big sheets ----

def test_circles(Sheet):
    """A formula that leads back to its own cell, directly or through others, gives `#CYCLE!`."""
    s = filled(Sheet, A1="=A1", B1="=C1+1", C1="=D1*2", D1="=B1", E1="=SUM(E1:E9)", F1="5")
    same([s.value(f"{c}1") for c in "ABCDEF"], ["#CYCLE!"] * 5 + [5])
    s.set("D1", "1")
    same([s.value(f"{c}1") for c in "BCD"], [3, 2, 1], "after the circle was opened")


def test_circles_that_are_not_used(Sheet):
    """What counts is which cells a formula names, not whether it uses them: `=IF(TRUE, 1, A1)` in `A1` is a circle."""
    s = filled(Sheet, A1="=IF(TRUE, 1, A1)", B1="=IF(FALSE, C1, 2)", C1="=B1", D1="=IFERROR(D1, 0)")
    same([s.value(f"{c}1") for c in "ABCD"], ["#CYCLE!"] * 4)


def test_outside_of_a_circle(Sheet):
    """Whoever builds on such a cell from outside of the circle gets this error like any other, so `IFERROR` can catch it there."""
    s = filled(Sheet, A1="=A2", A2="=A1", B1="=A1+1", C1="=IFERROR(A1, 7)", D1="=C1+1", E1="=IF(TRUE, 3, A1)")
    same([s.value(f"{c}1") for c in "BCDE"], ["#CYCLE!", 7, 8, 3])


def test_a_long_chain(Sheet):
    """A sheet with 20,000 formulas in which each builds on the one before has to work, and calculating it takes less than 5 seconds."""
    s, before = Sheet(), None
    s.set("A1", "1")
    for i in range(1, 20_000):
        a = f"{chr(65 + i // 9999)}{i % 9999 + 1}"
        s.set(a, f"={before or 'A1'}+1")
        before = a
    began = time.perf_counter()
    same(s.value(before), 20_000)
    s.set("A1", "2")
    same(s.value(before), 20_001, "after the first one has changed")
    true(time.perf_counter() - began < 20, "calculating it twice takes longer than 20 s")


def test_a_chain_the_other_way_round(Sheet):
    """A sheet with 20,000 formulas in which each builds on the one before has to work, and calculating it takes less than 5 seconds."""
    s = Sheet()
    for i in range(1, 9999):
        s.set(f"A{i}", f"=A{i + 1}+1")
    s.set("A9999", "1")
    same(s.value("A1"), 9999)


def test_the_same_cells_again_and_again(Sheet):
    """The same goes for formulas that name the same cells again and again: `=A1+A2`, `=A2+A3` and so on for hundreds of rows."""
    s = filled(Sheet, A1="1", A2="1")
    for i in range(3, 501):
        s.set(f"A{i}", f"=A{i - 2}+A{i - 1}")
    s.set("B1", "=A30")
    same(s.value("B1"), 832_040)
    true(abs(s.value("A500") / 1.394232245616977e104 - 1) < 1e-9, f"A500 is {s.value('A500')!r}")


# ---- changing more at once ----

def test_copying(Sheet):
    """Addresses in formulas move by the same distance"""
    s = filled(Sheet, A1="1", A2="2", B1="=A1*10", C5="old")
    s.copy("B1", "B2")
    s.copy("A1:B2", "C4")
    same((s.text("B2"), s.value("B2")), ("=A2*10", 20))
    same([s.text(a) for a in ("C4", "D4", "C5", "D5")], ["1", "=C4*10", "2", "=C5*10"])


def test_what_does_not_move(Sheet):
    """except for the parts with a `$` in front: `$A1`, `A$1`, `$A$1`"""
    s = filled(Sheet, C3="=A1+$A1+A$1+$A$1+SUM($A1:B$2)")
    s.copy("C3", "E6")
    same(s.text("E6"), "=C4+$A4+C$1+$A$1+SUM($A4:D$2)")


def test_copying_out_of_the_sheet(Sheet):
    """What would leave the sheet that way becomes `#REF!`: `=A1+1` in `B2`, copied to `B1`, is `=#REF!+1`."""
    s = filled(Sheet, B2="=A1+1", C3="=SUM(B2:C2)*A9")
    s.copy("B2", "B1")
    s.copy("C3", "B3")
    s.copy("C3", "D1")
    same((s.text("B1"), s.value("B1")), ("=#REF!+1", "#REF!"))
    same((s.text("B3"), s.text("D1")), ("=SUM(A2:B2)*#REF!", "=SUM(#REF!)*B7"))


def test_copying_leaves_the_rest_alone(Sheet):
    """Empty cells are copied too."""
    s = filled(Sheet, A1="1", B1='="A1"&A1', D1="x", E1="y")
    s.copy("A1:C1", "C1")
    same([s.text(f"{c}1") for c in "ABCDE"], ["1", '="A1"&A1', "1", '="A1"&C1', ""])


def test_copying_onto_itself(Sheet):
    """If source and target overlap, what was there before counts."""
    s = filled(Sheet, A1="1", A2="2", A3="3", B1="=A1")
    s.copy("A1:A3", "A2")
    same([s.text(f"A{i}") for i in range(1, 5)], ["1", "1", "2", "3"], "downwards")
    s.copy("A2:A4", "A1")
    same([s.text(f"A{i}") for i in range(1, 5)], ["1", "2", "3", "3"], "upwards")


def test_filling_a_range(Sheet):
    """If the source is a single cell, the target can also be a range, and every cell of it gets a copy."""
    s = filled(Sheet, A1="1", B1="=A1+$A$1")
    s.copy("A1", "A2:A3")
    s.copy("B1", "B1:C3")
    same(rows(s), [["1", "=A1+$A$1", "=B1+$A$1"], ["1", "=A2+$A$1", "=B2+$A$1"], ["1", "=A3+$A$1", "=B3+$A$1"]])


def test_inserting_rows(Sheet):
    """Formulas go on naming the same cells after that, wherever these are then, with `$` or without."""
    s = filled(Sheet, A1="1", A2="2", A3="=A1+A2+$A$2", B1="=A3")
    s.insert_rows(2)
    same(rows(s, "B"), [["1", "=A4"], ["", ""], ["2", ""], ["=A1+A3+$A$3", ""]])
    s.insert_rows(1, 2)
    same((s.cells(), s.text("A6"), s.value("B3")), (["A3", "B3", "A5", "A6"], "=A3+A5+$A$5", 5))


def test_ranges_that_grow(Sheet):
    """A range grows when something is inserted between its first and last row or column"""
    s = filled(Sheet, A1="1", A2="2", A3="3", B5="=SUM(A1:A3)", B6="=SUM(A2:A3)")
    s.insert_rows(3)
    same((s.text("B6"), s.text("B7")), ("=SUM(A1:A4)", "=SUM(A2:A4)"), "inside")
    s.insert_rows(2)
    same((s.text("B7"), s.text("B8")), ("=SUM(A1:A5)", "=SUM(A3:A5)"), "inside of one, before the other")
    s.insert_rows(6)
    same(s.text("B8"), "=SUM(A1:A5)", "after both")


def test_deleting_rows(Sheet):
    """An address whose cell was deleted becomes `#REF!`, and so does a range of which nothing is left."""
    s = filled(Sheet, A1="1", A2="2", A3="3", A4="4", A5="5", B5="=A1+A3+A4", B1="=SUM(A2:A3)", C1="=A5")
    s.delete_rows(2, 2)
    same(rows(s), [["1", "=SUM(#REF!)", "=A3"], ["4", "", ""], ["5", "=A1+#REF!+A2", ""]])
    same((s.value("B1"), s.value("B3"), s.value("C1")), ("#REF!", "#REF!", 5))


def test_ranges_that_shrink(Sheet):
    """shrinks when a part of it is deleted"""
    for at, count, want in ((3, 2, "A2:A4"), (1, 3, "A1:A3"), (5, 3, "A2:A4"), (2, 1, "A2:A5"), (6, 1, "A2:A5"), (7, 1, "A2:A6"), (1, 1, "A1:A5"), (2, 5, "#REF!"), (1, 8, "#REF!")):
        s = filled(Sheet, A9="9", B20="=SUM(A2:A6)")
        s.delete_rows(at, count)
        same(s.text(f"B{20 - count}"), f"=SUM({want})", f"delete_rows({at}, {count}) with A2:A6")


def test_columns(Sheet):
    """do the same with columns, which are given as letters"""
    s = filled(Sheet, A1="1", B1="2", C1="3", D1="=SUM(A1:C1)+$B1", Z1="=B1", AA1="=Z1")
    s.insert_columns("B")
    same([s.text(a) for a in ("B1", "C1", "E1", "AA1", "AB1")], ["", "2", "=SUM(A1:D1)+$C1", "=C1", "=AA1"])
    s.delete_columns("c", 2)
    same([s.text(a) for a in ("A1", "B1", "C1", "Y1", "Z1")], ["1", "", "=SUM(A1:B1)+#REF!", "=#REF!", "=Y1"])


def test_nothing_else_in_the_text_changes(Sheet):
    """Nothing else in their text changes."""
    s = filled(Sheet, B5='= IF( A5 >2,"A5 ""A5""",  sum(A4:A6 ) )  & 5')
    s.insert_rows(1)
    same(s.text("B6"), '= IF( A6 >2,"A5 ""A5""",  sum(A5:A7 ) )  & 5')
    s.insert_rows(9)
    same(s.text("B6"), '= IF( A6 >2,"A5 ""A5""",  sum(A5:A7 ) )  & 5')


def test_out_of_the_sheet(Sheet):
    """If a cell that isn't empty would be pushed out of the sheet, it's a `ValueError`, and nothing changes. The same goes for `copy`."""
    s = filled(Sheet, A9998="x", ZY1="y", A1="1", A2="=A1")
    before = [(c, s.text(c)) for c in s.cells()]
    fails("out of the sheet", lambda: s.insert_rows(5, 2), lambda: s.insert_columns("B", 2), lambda: s.copy("A1:A2", "A9999"), lambda: s.copy("A1:B1", "ZZ1") or s.copy("A2:A1", "B9999"))
    same([(c, s.text(c)) for c in s.cells() if c != "ZZ1"], before)
    s.insert_rows(5)
    same(s.text("A9999"), "x")


def test_undo_and_redo(Sheet):
    """Both can be called several times in a row, and give `True`, or `False` if there is nothing to take back or to do again."""
    s = Sheet()
    same((s.undo(), s.redo()), (False, False), "at the beginning")
    s.set("A1", "1")
    s.set("A1", "2")
    s.set("B1", "=A1")
    same((s.undo(), s.text("B1"), s.value("A1")), (True, "", 2))
    same((s.undo(), s.value("A1"), s.undo(), s.value("A1"), s.undo()), (True, 1, True, None, False))
    same((s.redo(), s.redo(), s.redo(), s.redo(), s.value("B1")), (True, True, True, False, 2))


def test_undo_of_bigger_changes(Sheet):
    """`undo()` takes back the last change, which is one call of `set`, `copy`, `insert_…` or `delete_…`"""
    s = filled(Sheet, A1="1", A2="2", A3="=SUM(A1:A2)", B2="=A2")
    states = [rows(s)]
    for change in (lambda: s.delete_rows(2), lambda: s.insert_rows(1, 3), lambda: s.copy("A4:A5", "B4"), lambda: s.insert_columns("A"), lambda: s.delete_columns("B", 2), lambda: s.copy("A1", "A1:C9")):
        change()
        states.append(rows(s))
    for i in (5, 4, 3, 2, 1, 0):
        same((s.undo(), rows(s)), (True, states[i]), f"undo number {6 - i}")
    same(s.value("A3"), 3, "the sum")
    for i in range(1, 7):
        same((s.redo(), rows(s)), (True, states[i]), f"redo number {i}")


def test_nothing_to_do_again_after_a_change(Sheet):
    """After a new change there is nothing to do again."""
    s = filled(Sheet, A1="1", A2="2")
    s.undo()
    s.set("A3", "3")
    same((s.redo(), s.cells(), s.undo(), s.cells(), s.redo(), s.cells()), (False, ["A1", "A3"], True, ["A1"], True, ["A1", "A3"]))
    fails("a cell that doesn't exist", lambda: s.set("A0", "x"))
    same((s.undo(), s.cells()), (True, ["A1"]), "after a call that failed")


# ---- in and out ----

def test_the_list_of_cells(Sheet):
    """`cells()` gives a list of the addresses of all cells that aren't empty, row by row."""
    s = filled(Sheet, B2="1", AA1="2", Z1="3", A10="=1/0", A2='=""', C1="")
    same(list(s.cells()), ["Z1", "AA1", "A2", "B2", "A10"])


def test_to_csv(Sheet):
    """Values with a comma, a quote or a line break are in quotes, with quotes inside doubled. An empty sheet gives `""`."""
    same(Sheet().to_csv(), "")
    s = filled(Sheet, A1="a,b", B1='say "hi"', C1="two\nlines", B3="=1/3", A3="TRUE", C3="=1/0")
    same(s.to_csv(), '"a,b","say ""hi""","two\nlines"\r\n,,\r\nTRUE,0.3333333333,#DIV/0!\r\n')
    s = filled(Sheet, B2="1.50")
    same(s.to_csv(), ",\r\n,1.5\r\n", "beginning at A1")


def test_from_csv(Sheet):
    """Every value goes in as if it were typed, with one exception: nothing becomes a formula. What begins with `=` gets a `'` in front, and so it's text."""
    s = Sheet.from_csv('name,price\r\n"Tea, green",2.50\r\n=1+1,true\r\n,"a ""b""\nc"\r\n')
    same([s.value(a) for a in ("A1", "B1", "A2", "B2", "A3", "B3", "A4", "B4")], ["name", "price", "Tea, green", 2.5, "=1+1", True, None, 'a "b"\nc'])
    same((s.text("A3"), len(s.cells())), ("'=1+1", 7))
    same(Sheet.from_csv("a\nb\n").cells(), ["A1", "A2"], "with other line ends")
    same(Sheet.from_csv("").cells(), [])


def test_there_and_back(Sheet):
    """makes a sheet of such a text"""
    s = filled(Sheet, A1="a,\"b\"", C1="x\r\ny", B2="12", A3=" space ")
    text = s.to_csv()
    same([*csv.reader(io.StringIO(text, newline=""))], [['a,"b"', "", "x\r\ny"], ["", "12", ""], [" space ", "", ""]], "read with Python's csv")
    same(Sheet.from_csv(text).to_csv(), text)
    same(Sheet.from_csv(filled(Sheet, A1="x", A3="y").to_csv()).cells(), ["A1", "A3"], "with an empty row")


def test_saving(Sheet):
    """`save()` gives everything that's in the cells as one text, and `Sheet.load(text)` makes the same sheet of it again, without the changes that could be undone."""
    s = filled(Sheet, A1="'12", B2="=A1&\"\n\"", ZZ9999="Größe 🎸", C1=" 5 ", D1="=1+", E1="'")
    text = s.save()
    true(isinstance(text, str), f"save() gives {type(text).__name__}")
    other = Sheet.load(text)
    same([(c, other.text(c), other.value(c)) for c in other.cells()], [(c, s.text(c), s.value(c)) for c in s.cells()])
    same(other.undo(), False, "undo")
    same(Sheet.load(Sheet().save()).cells(), [], "an empty sheet")
    other.set("A1", "x")
    same(s.text("A1"), "'12", "the first sheet")
