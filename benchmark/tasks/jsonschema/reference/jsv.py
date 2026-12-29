"""Not our work: a well-known library (jsonschema), only here to show that the tests are right."""
from jsonschema import Draft202012Validator, validators
from referencing import Registry
from referencing.jsonschema import DRAFT202012


def valid(schema, instance, documents=None):
    known = Registry().with_resources((k, DRAFT202012.create_resource(v)) for k, v in (documents or {}).items())
    return Draft202012Validator(schema, registry=known).is_valid(instance)
