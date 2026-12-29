"""Not our work: tomli, the library that became Python's own tomllib. Only here to show that the tests are right."""
from pip._vendor import tomli


def loads(data):
    return tomli.loads(data.decode())
