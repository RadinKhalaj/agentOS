"""Not our work: a well-known library (chevron). It only knows the required parts, so it can't pass the optional ones."""
import chevron


def render(template, data, partials=None):
    return chevron.render(template, data, partials_dict=partials or {})
