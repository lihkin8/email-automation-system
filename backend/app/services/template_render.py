"""Template variable rendering for campaign emails.

Single source of truth for resolving the placeholder context from a
``Recruiter`` (and the sending ``User``) and rendering Jinja-style
templates. Used by both ``campaign_preview`` and the actual send paths
so previews always match what recipients receive.

Templates are written by users, so they are untrusted. Only variables, simple
filters and ``if`` blocks are accepted: anything that can loop, call, assign or
do arithmetic is rejected before it is compiled, and what remains runs in
Jinja's sandbox.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from jinja2 import ChainableUndefined, TemplateSyntaxError, nodes
from jinja2.sandbox import ImmutableSandboxedEnvironment

from app.models import Recruiter, User

MAX_SUBJECT_LENGTH = 255  # The emails.subject and templates.subject columns.
MAX_BODY_LENGTH = 100_000

_ALLOWED_NODES = (
    nodes.Template, nodes.Output, nodes.TemplateData, nodes.Name, nodes.Const,
    nodes.Getattr, nodes.Getitem, nodes.Filter, nodes.Test, nodes.Keyword,
    nodes.If, nodes.CondExpr, nodes.Compare, nodes.Operand, nodes.And, nodes.Or,
    nodes.Not, nodes.List, nodes.Tuple,
)
# No filter here can make its output much longer than its input.
_ALLOWED_FILTERS = frozenset({
    "capitalize", "count", "d", "default", "e", "escape", "first", "float",
    "int", "last", "length", "lower", "string", "striptags", "title", "trim",
    "truncate", "upper",
})
_ALLOWED_TESTS = frozenset({
    "!=", "==", "defined", "eq", "equalto", "even", "false", "in", "ne",
    "none", "number", "odd", "string", "true", "undefined",
})
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]+")

logger = logging.getLogger(__name__)


class TemplateError(ValueError):
    """A template that cannot be accepted or rendered. The message is safe to show.

    ``reason`` says what kind of problem it is without quoting the template.
    """

    def __init__(self, message: str, *, reason: str):
        super().__init__(message)
        self.reason = reason


def _environment(*, autoescape: bool) -> ImmutableSandboxedEnvironment:
    env = ImmutableSandboxedEnvironment(undefined=ChainableUndefined, autoescape=autoescape)
    env.globals.clear()  # No range(), cycler, lipsum and so on.
    return env


# Contact values are escaped in HTML bodies. Subjects are plain text.
_html_env = _environment(autoescape=True)
_text_env = _environment(autoescape=False)


def _check_node(node: nodes.Node) -> None:
    if not isinstance(node, _ALLOWED_NODES):
        raise TemplateError(
            "Templates can only use {{ variables }}, simple filters and {% if %} blocks",
            reason=f"unsupported construct ({type(node).__name__})",
        )
    if isinstance(node, nodes.Filter) and node.name not in _ALLOWED_FILTERS:
        raise TemplateError(
            f"The filter '{node.name}' is not supported", reason="unsupported filter"
        )
    if isinstance(node, nodes.Test) and node.name not in _ALLOWED_TESTS:
        raise TemplateError(f"The test '{node.name}' is not supported", reason="unsupported test")
    if isinstance(node, nodes.Getattr) and node.attr.startswith("_"):
        raise TemplateError(
            "Names starting with an underscore are not supported", reason="underscore name"
        )
    if isinstance(node, nodes.Getitem) and not (
        isinstance(node.arg, nodes.Const) and not str(node.arg.value).startswith("_")
    ):
        raise TemplateError("Only simple lookups are supported", reason="unsupported lookup")
    for child in node.iter_child_nodes():
        _check_node(child)


def validate_template(source: str, *, max_length: int | None = MAX_BODY_LENGTH) -> None:
    """Raise TemplateError if ``source`` is too long, malformed or not allowed."""
    if max_length is not None and len(source) > max_length:
        raise TemplateError(
            f"Template is longer than {max_length} characters", reason="too long"
        )
    if "\x00" in source:  # PostgreSQL cannot store it.
        raise TemplateError("Template contains a NUL character", reason="NUL character")
    try:
        _check_node(_text_env.parse(source))
    except TemplateError:
        raise
    except TemplateSyntaxError as exc:  # Jinja's message is about the user's own text.
        raise TemplateError(
            f"Template syntax error: {exc}", reason=f"syntax error on line {exc.lineno}"
        ) from exc
    except Exception as exc:  # Such as recursion on deep nesting: Python's own words.
        raise TemplateError(
            "Template is too complicated to read", reason="too complicated to read"
        ) from exc


def build_recruiter_context(recruiter: Recruiter, user: User | None = None) -> dict[str, Any]:
    """Build the variable map exposed to templates for a single recipient.

    Mirrors what the design spec advertises in the variables sidebar.
    Unknown variables render as empty strings via ``ChainableUndefined``.
    """
    name = recruiter.name or ""
    first_name = name.split(" ")[0] if name else ""
    return {
        "company": recruiter.company or "",
        "company_name": recruiter.company or "",
        "recruiter_name": name,
        "first_name": first_name,
        "email": recruiter.email or "",
        "your_name": (user.name if user is not None else "") or "",
    }


def _render(env: ImmutableSandboxedEnvironment, text: str | None, ctx: dict[str, Any]) -> str:
    """Render ``text`` using ``ctx``; ``None`` renders as an empty string.

    Missing variables render as empty (lenient) so existing templates that
    reference unsupported placeholders don't blow up the send.
    """
    if not text:
        return ""
    # Rows saved before validation existed are checked here too.
    validate_template(text, max_length=None)
    try:
        return env.from_string(text).render(**ctx)
    except Exception as exc:
        # The message is Python's, and can repeat a contact's details.
        logger.warning("A template could not be rendered: %s", type(exc).__name__)
        raise TemplateError(
            "This template could not be rendered. Check how it uses variables and filters.",
            reason="fails to render",
        ) from exc


def render_body(text: str | None, ctx: dict[str, Any]) -> str:
    """Render an HTML body. Values are escaped; the template's own HTML is kept."""
    return _render(_html_env, text, ctx)


def render_subject(text: str | None, ctx: dict[str, Any]) -> str:
    """Render a subject line: plain text on a single line that fits the database."""
    return _CONTROL_CHARACTERS.sub(" ", _render(_text_env, text, ctx))[:MAX_SUBJECT_LENGTH]
