"""Templates are written by users, so rendering must not expose Python internals."""

import pytest

from app.services import template_render
from app.services.template_render import render_template_string

CTX = {
    "company": "Acme",
    "company_name": "Acme",
    "recruiter_name": "Ada Lovelace",
    "first_name": "Ada",
    "email": "ada@example.com",
    "your_name": "Sam",
}


def _render_or_blocked(source: str) -> str:
    """The rendered text, or an empty string if rendering was refused."""
    try:
        return render_template_string(source, CTX)
    except template_render.TemplateRenderError:
        return ""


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
    assert _render_or_blocked(probe.format(name=name)) == ""


@pytest.mark.parametrize(
    "source",
    [
        "{{ cycler.__init__.__globals__ }}",
        "{{ joiner.__init__.__globals__ }}",
        "{{ namespace.__init__.__globals__ }}",
        "{{ lipsum.__globals__ }}",
        "{{ cycler(1).__class__ }}",
        "{{ joiner().__class__ }}",
        "{{ namespace().__class__ }}",
        "{{ self.__class__ }}",
        "{{ company.__class__.__name__.upper() }}",
    ],
)
def test_default_globals_do_not_expose_internals(source):
    assert _render_or_blocked(source) == ""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Hi {{ first_name }} at {{ company }}", "Hi Ada at Acme"),
        ("{{ unknown }}{{ unknown.deeper['still'] }}", ""),
        ("{% if company %}yes{% else %}no{% endif %}", "yes"),
        ("{% for word in recruiter_name.split() %}{{ loop.index }}{{ word }};{% endfor %}", "1Ada;2Lovelace;"),
        ("{% set n = namespace(total=0) %}{% set n.total = 2 %}{{ n.total }}", "2"),
        ("{{ company|upper }} {{ company.lower() }} {{ company.replace('A', 'a') }}", "ACME acme acme"),
        ("{{ '{} {x}'.format(company, x=first_name) }}", "Acme Ada"),
        ("{{ '{x}'.format_map({'x': company}) }}", "Acme"),
        ("{% for x in range(3) %}{{ cycler('a', 'b').next() }}{% endfor %}", "aaa"),
        ("<b>{{ company }} & co</b>", "<b>Acme & co</b>"),
    ],
)
def test_ordinary_templates_still_render(source, expected):
    assert render_template_string(source, CTX) == expected


@pytest.mark.parametrize(
    "source",
    ["{% if %}", "{{ 1 / 0 }}", "{{ company.__class__() }}", "{% include 'other' %}", "{{ range(10**9) }}"],
)
def test_rendering_failures_raise_one_error_without_internal_detail(source):
    with pytest.raises(template_render.TemplateRenderError) as caught:
        render_template_string(source, CTX)

    assert str(caught.value) == "Template could not be rendered. Check its subject and body."
