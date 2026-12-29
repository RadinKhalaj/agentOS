"""Not our work: a well-known library (jmespath), only here to show that the tests are right."""
import jmespath
from jmespath import exceptions as x

KINDS = [(x.UnknownFunctionError, "unknown-function"), (x.ArityError, "invalid-arity"), (x.JMESPathTypeError, "invalid-type"), (x.ParseError, "syntax"), (x.EmptyExpressionError, "syntax")]


class QueryError(ValueError):
    def __init__(self, message, kind):
        super().__init__(message)
        self.kind = kind


def search(expression, data):
    try:
        return jmespath.search(expression, data)
    except (x.JMESPathError, ValueError) as e:
        raise QueryError(str(e), next((k for c, k in KINDS if isinstance(e, c)), "invalid-value")) from None
