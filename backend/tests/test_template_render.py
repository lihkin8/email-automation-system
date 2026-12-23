"""Templates are written by users, so rendering must not run their code."""
import pytest

from app.services.template_render import (
    TemplateError,
    render_body,
    render_subject,
    validate_template,
)

CTX = {
    "first_name": "Ada",
    "company": "Acme <script>alert(1)</script> & Co",
    "your_name": "Sam",
}

ESCAPES = [
    "{{ cycler.__init__.__globals__.os.popen('id').read() }}",
    "{{ first_name.__class__.__mro__ }}",
    "{{ first_name['__class__'] }}",
    "{{ first_name|attr('__class__') }}",
    "{{ lipsum.__globals__ }}",
    "{% for c in [].__class__.__base__.__subclasses__() %}{{ c }}{% endfor %}",
    "{{ range(10**9)|list }}",
    "{{ 'a' * 10**9 }}",
    "{{ 9 ** 9 ** 9 }}",
    "{% for i in range(100000) %}x{% endfor %}",
    "{% set a = company ~ company %}{{ a }}",
    "{% macro m() %}x{% endmacro %}{{ m() }}",
    "{% include 'x' %}",
    "{{ first_name|center(1000000000) }}",
    "{{ first_name|replace('A', 'AAAAAAAAAA') }}",
    "{{ first_name.upper() }}",
    "{{ company|safe }}",
]


@pytest.mark.parametrize("source", ESCAPES)
def test_dangerous_templates_are_rejected(source):
    with pytest.raises(TemplateError):
        validate_template(source)
    for render in (render_subject, render_body):
        with pytest.raises(TemplateError):
            render(source, CTX)


@pytest.mark.parametrize("source", ["{{ first_name ", "{% if %}x{% endif %}", "{% if 1 %}open"])
def test_bad_syntax_is_rejected(source):
    with pytest.raises(TemplateError):
        validate_template(source)


def test_deeply_nested_templates_are_rejected_not_crashed():
    with pytest.raises(TemplateError):
        validate_template("{{ " + "(" * 5000 + "1" + ")" * 5000 + " }}")


def test_values_are_escaped_in_bodies_and_the_template_html_is_kept():
    out = render_body('<p class="a">{{ company }} &mdash; hi</p>', CTX)

    assert out == (
        '<p class="a">Acme &lt;script&gt;alert(1)&lt;/script&gt; &amp; Co &mdash; hi</p>'
    )


def test_values_are_not_escaped_in_subjects():
    assert render_subject("Hi {{ company }}", CTX) == f"Hi {CTX['company']}"


def test_subjects_cannot_add_headers():
    subject = render_subject("Hi\r\n{{ first_name }}", {"first_name": "Ada\r\nBcc: x@example.com"})

    assert "\r" not in subject and "\n" not in subject


def test_subjects_fit_the_database_column():
    assert len(render_subject("{{ company }}" * 30, CTX)) == 255


def test_unknown_variables_render_empty():
    assert render_body("a{{ nope }}{{ nope.deeper.still }}{{ nope['x'] }}b", {}) == "ab"


@pytest.mark.parametrize(
    "source, expected",
    [
        ("{% if first_name %}Hi {{ first_name }}{% else %}Hello{% endif %}", "Hi Ada"),
        ("{% if nope %}x{% elif company and not nope %}y{% endif %}", "y"),
        ("{% if first_name == 'Ada' %}y{% endif %}", "y"),
        ("{% if nope is defined %}x{% endif %}", ""),
        ("{{ nope|default('there') }}", "there"),
        ("{{ first_name|upper }} {{ first_name|lower|title }}", "ADA Ada"),
        ("{{ first_name if first_name else 'there' }}", "Ada"),
        ("{# note #}{{ your_name|trim }}", "Sam"),
    ],
)
def test_ordinary_template_syntax_still_works(source, expected):
    validate_template(source)
    assert render_body(source, CTX) == expected


def test_comparing_an_unknown_variable_fails_cleanly():
    with pytest.raises(TemplateError):
        render_body("{% if nope > 1 %}x{% endif %}", {})


def test_a_render_failure_does_not_repeat_python_or_the_contact():
    with pytest.raises(TemplateError) as caught:
        render_body("{{ first_name in 5 }}", {"first_name": "Zebedee"})

    assert str(caught.value) == (
        "This template could not be rendered. Check how it uses variables and filters."
    )


def test_a_syntax_error_still_says_what_is_wrong():
    with pytest.raises(TemplateError, match="Template syntax error: .+"):
        validate_template("{{ name ")
