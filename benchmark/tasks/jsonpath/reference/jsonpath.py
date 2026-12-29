"""Not our work: a well-known library (jsonpath-rfc9535), only here to show that the tests are right."""
import jsonpath_rfc9535 as real


class QueryError(ValueError):
    pass


def nodes(query, data):
    try:
        return real.find(query, data)
    except real.JSONPathError as e:
        raise QueryError(str(e)) from None


def find(query, data):
    return [n.value for n in nodes(query, data)]


def locate(query, data):
    return [n.path() for n in nodes(query, data)]
