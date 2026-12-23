"""Templates are written by users, so rendering must not expose Python internals."""

import pytest

from app.services.template_render import TemplateError, render_body, render_subject

CTX = {
    "company": "Acme",
    "company_name": "Acme",
    "recruiter_name": "Ada Lovelace",
    "first_name": "Ada",
    "email": "ada@example.com",
    "your_name": "Sam",
}


def _assert_rejected(source: str) -> None:
    for render in (render_subject, render_body):
        with pytest.raises(TemplateError):
            render(source, CTX)


@pytest.mark.parametrize("name", [*CTX, "missing", "missing.deeper"])
@pytest.mark.parametrize(
    "probe",
    [
        "{{{{ {name}.__class__ }}}}",
        "{{{{ {name}['__class__'] }}}}",
        "{{{{ {name}|attr('__class__') }}}}",
        "{{{{ '{{0.__class__}}'.format({name}) }}}}",
        "{{{{ '{{x.__class__}}'.format_map({{'x': {name}}}) }}}}",
        "{{{{ ('{{0.__class__}}'|attr('format'))({name}) }}}}",
        "{{% for f in ['{{0.__class__}}']|map('attr', 'format') %}}{{{{ f({name}) }}}}{{% endfor %}}",
    ],
)
def test_context_values_do_not_expose_their_class(name, probe):
    _assert_rejected(probe.format(name=name))


@pytest.mark.parametrize(
    "source",
    [
        "{{ joiner.__init__.__globals__ }}",
        "{{ namespace.__init__.__globals__ }}",
        "{{ cycler(1).__class__ }}",
        "{{ joiner().__class__ }}",
        "{{ namespace().__class__ }}",
        "{{ self.__class__ }}",
        "{{ company.__class__.__name__.upper() }}",
    ],
)
def test_default_globals_do_not_expose_internals(source):
    _assert_rejected(source)


@pytest.mark.parametrize(
    "source",
    [
        "{% for word in recruiter_name.split() %}{{ loop.index }}{{ word }};{% endfor %}",
        "{% set n = namespace(total=0) %}{% set n.total = 2 %}{{ n.total }}",
        "{{ company.lower() }} {{ company.replace('A', 'a') }}",
        "{{ '{} {x}'.format(company, x=first_name) }}",
        "{{ '{x}'.format_map({'x': company}) }}",
        "{% for x in range(3) %}{{ cycler('a', 'b').next() }}{% endfor %}",
    ],
)
def test_loops_assignments_and_calls_are_rejected(source):
    _assert_rejected(source)
