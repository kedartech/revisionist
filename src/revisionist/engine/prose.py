"""Document prose (realism, Phase 4): a page's body lines written out in its author's voice.

The prose model reads pages, never truth: a ``ProseWriter`` takes ``DocumentView``s
and an ``Author`` (a name and the card's voice), and passing a ``State`` or a
``DocumentTruth`` is a type error before it is a leak. The engine batches pages by
author, one call per author per wake, and checks every number in the reply against
the page (``core.realism.prose``); a page whose prose states a figure it does not
carry keeps its body lines alone.

``TemplateProseWriter`` is the offline path: plain period sentences, no model.

A wake's narrative (``wake_narrative``) is written here too, one ``Brief`` a call: the
public news from public facts, or one seat's account from facts its own view holds.
``ClaudeNarrativeWriter`` sends a brief and nothing else; the checks and the plain
account a refused draft falls back to live in ``engine.wake_narrative``.
"""

import hashlib
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import Field

from revisionist.core._base import Model
from revisionist.core.events import CallCost
from revisionist.core.ids import DocumentId, EntityId
from revisionist.core.realism.document import DocumentKind, DocumentView
from revisionist.core.realism.prose import invented_numbers, numbers_in
from revisionist.core.state import State
from revisionist.engine.llm import Request, Transport, prompt_text, prompt_version, quote_player
from revisionist.engine.prose_context import band, page_context

PROSE_MODEL = "claude-sonnet-5-5"
"""[proposed] The P0 A/B (``scripts/prose_ab.py``) decides; ``REVISIONIST_MODEL_PROSE``
overrides it per call, as for every call class."""
log = logging.getLogger(__name__)


class Author(Model):
    """Who wrote a batch: what the prose model may know of them."""

    entity: EntityId
    name: str
    office: str = ""
    voice: str = ""
    to: dict[DocumentId, str] = Field(default_factory=dict)
    """The office each private page is addressed to; a public page has none."""
    context: dict[DocumentId, dict[str, Any]] = Field(default_factory=dict)
    """Why each private page is written (``prose_context.page_context``): its reader, the
    reader's own words for the order it answers, its purpose, the author's aims."""
    refused: dict[DocumentId, str] = Field(default_factory=dict)
    """Why the last draft of a page was refused, for the one second draft it gets."""


class Written(Model):
    """A writer's reply: prose by page, and what the call cost."""

    prose: dict[DocumentId, str]
    cost: CallCost | None = None


class ProseWriter(Protocol):
    """Pages and their author in, prose out. Takes views only; never a ``State``."""

    def write(self, author: Author, pages: Sequence[DocumentView]) -> Written: ...


def _addressee(state: State, page: DocumentView) -> str:
    """The office on the card of each person a holder seat embodies, joined with " and ".
    Empty for a public page, or when no holder has a card."""
    offices = [
        card.office
        for seat in sorted(page.scope.known_by)
        if (card := state.cards.get(state.seats[seat].embodies)) is not None
    ]
    return " and ".join(offices)


def author_of(state: State, entity: EntityId, pages: Sequence[DocumentView] = ()) -> Author:
    """The author block for ``entity``: the name, the office, the card's voice, who each
    of ``pages`` is addressed to and why it is written. Read here, from the state, so no
    writer ever needs one."""
    card = state.cards.get(entity)
    outlet = state.outlets.get(entity) if card is None else None
    return Author(
        entity=entity,
        name=state.entities[entity].name,
        office=card.office if card is not None else "newspaper" if outlet is not None else "",
        voice=card.voice if card is not None else outlet.voice if outlet is not None else "",
        to={p.doc_id: to for p in pages if (to := _addressee(state, p))},
        context={p.doc_id: ctx for p in pages if (ctx := page_context(state, p))},
    )


def _views_only(pages: Sequence[object]) -> Sequence[DocumentView]:
    for page in pages:
        if not isinstance(page, DocumentView):
            raise TypeError(f"a prose writer takes DocumentView pages, not {type(page).__name__}")
    return pages  # type: ignore[return-value]


# --- the model ---------------------------------------------------------------------


PROSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "pages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"doc_id": {"type": "string"}, "prose": {"type": "string"}},
                "required": ["doc_id", "prose"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["pages"],
    "additionalProperties": False,
}


def page_lines(page: DocumentView, author: Author) -> dict[str, Any]:
    """One page as the prompt shows it: the view's fields and the lines that carry a
    figure. A line with no figure is left out, so the page says nothing about it."""
    return {
        "doc_id": page.doc_id,
        "kind": page.kind.value,
        "title": page.title,
        "author": author.name,
        **({"to": author.to[page.doc_id]} if page.doc_id in author.to else {}),
        **({"length": f"{b.low} to {b.high} words"} if (b := band(page)) is not None else {}),
        "issued": page.issued.isoformat(),
        "arrives": page.arrives.isoformat(),
        "channel": page.channel.value,
        "classification": page.classification.value,
        "lines": [
            {
                "label": line.label,
                "value": line.value,
                **({"unit": line.unit} if line.unit else {}),
            }
            for line in page.body
            if line.value is not None
        ],
        **(
            {"context": _quoted(author.context[page.doc_id])}
            if page.doc_id in author.context
            else {}
        ),
        **(
            {
                "refused": f"Your last draft of this page was refused: it {why}. "
                "Write it again without that fault."
            }
            if (why := author.refused.get(page.doc_id))
            else {}
        ),
    }


def _quoted(context: dict[str, Any]) -> dict[str, Any]:
    """The page's context with the reader's own words as a quoted block."""
    asked = context.get("asked")
    return {**context, "asked": quote_player(asked)} if isinstance(asked, str) else context


def prose_prompt(author: Author, pages: Sequence[DocumentView]) -> str:
    """The author block first, so a provider cache can reuse it across wakes; the pages last."""
    head = f"## Author\n{author.name}" + (f", {author.office}" if author.office else "")
    voice = f"\nVoice: {author.voice}" if author.voice else ""
    body = json.dumps([page_lines(p, author) for p in pages], ensure_ascii=False)
    return f"{head}{voice}\n\n## Pages to write\n{body}\n\nWrite each page."


@dataclass
class ClaudeProseWriter:
    """One call per batch through ``Transport``. Never sees ``State``."""

    transport: Transport
    model: str = PROSE_MODEL
    max_usd: float = 0.25
    requests: list[Request] = field(default_factory=list)

    def request(self, author: Author, pages: Sequence[DocumentView]) -> Request:
        return Request(
            call_class="prose",
            model=self.model,
            system=prompt_text("document_prose"),
            prompt=prose_prompt(author, _views_only(pages)),
            schema=PROSE_SCHEMA,
            max_usd=self.max_usd,
            player_text=any("asked" in author.context.get(p.doc_id, {}) for p in pages),
        )

    def write(self, author: Author, pages: Sequence[DocumentView]) -> Written:
        req = self.request(author, pages)
        self.requests.append(req)
        reply = self.transport.call(req)
        out: dict[DocumentId, str] = {}
        items = reply.output.get("pages", []) if isinstance(reply.output, dict) else []
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("prose"), str):
                out[DocumentId(str(item.get("doc_id")))] = item["prose"].strip()
        return Written(prose=out, cost=reply.cost("prose"))


# --- offline -------------------------------------------------------------------------


_OPENING: dict[DocumentKind, str] = {
    DocumentKind.LETTER: "Dear Sir,\n\n",
    DocumentKind.MEMO: "Memorandum.\n\n",
    DocumentKind.CABLE: "",
    DocumentKind.WHIP_COUNT: "Sir,\n\nMy count stands as follows. ",
}

_ADDRESSED_OPENING: dict[DocumentKind, str] = {
    DocumentKind.LETTER: "To the {to}:\n\n",
    DocumentKind.MEMO: "Memorandum for the {to}.\n\n",
    DocumentKind.WHIP_COUNT: "To the {to}:\n\nMy count stands as follows. ",
}


_ACKNOWLEDGEMENT: dict[DocumentKind, str] = {
    DocumentKind.CABLE: "Message received. Fuller report follows.",
    DocumentKind.LETTER: "I acknowledge your last and will send fuller particulars shortly.",
    DocumentKind.MEMO: "Noted. A fuller paper will follow.",
}


def _figure(value: int | str) -> str:
    return f"{value:,}" if isinstance(value, int) else value


def template_prose(author: Author, page: DocumentView) -> str:
    """The page's lines as plain period sentences. States no figure the page lacks."""
    said: list[str] = []
    for line in page.body:
        if line.value is not None:
            unit = f" {line.unit}" if line.unit else ""
            said.append(f"{line.label}: {_figure(line.value)}{unit}.")
    if not said:
        said.append(_ACKNOWLEDGEMENT.get(page.kind, "Your attention is drawn to this matter."))
    stop = " STOP " if page.kind is DocumentKind.CABLE else " "
    to = author.to.get(page.doc_id)
    opening = (
        _ADDRESSED_OPENING[page.kind].format(to=to)
        if to and page.kind in _ADDRESSED_OPENING
        else _OPENING.get(page.kind, "I have the honour to report as follows. ")
    )
    return f"{opening}{stop.join(said)}\n\n{author.name}"


class TemplateProseWriter:
    """The offline writer: no model, no cost."""

    def __init__(self) -> None:
        self.calls = 0

    def write(self, author: Author, pages: Sequence[DocumentView]) -> Written:
        self.calls += 1
        return Written(prose={p.doc_id: template_prose(author, p) for p in _views_only(pages)})


# --- the check -------------------------------------------------------------------------


@dataclass(frozen=True)
class Rejected:
    doc_id: DocumentId
    reason: str


def accepted(
    pages: Sequence[DocumentView], written: Written, author: Author | None = None
) -> tuple[dict[DocumentId, str], list[Rejected]]:
    """The prose that passes: one per page asked for, non-empty, within length and
    stating no figure the page lacks, apart from one in the reader's own words for the
    order the page answers (``author.context``). The rest is logged and dropped."""
    keep: dict[DocumentId, str] = {}
    dropped: list[Rejected] = []
    for page in pages:
        text = written.prose.get(page.doc_id)
        if not text:
            dropped.append(Rejected(page.doc_id, "returned no text for the page"))
            continue
        if len(text) > 4000:
            dropped.append(Rejected(page.doc_id, f"ran to {len(text)} characters, over 4000"))
            continue
        asked = author.context.get(page.doc_id, {}).get("asked", "") if author else ""
        invented = tuple(n for n in invented_numbers(text, page) if n not in numbers_in(asked))
        if invented:
            figures = ", ".join(invented)
            dropped.append(Rejected(page.doc_id, f"states figures not on the page: {figures}"))
            continue
        keep[page.doc_id] = text
    for r in dropped:
        log.warning("prose for %s dropped: %s", r.doc_id, r.reason)
    return keep, dropped


def prose_prompt_version() -> str:
    return "document_prose=" + prompt_version("document_prose")


# --- a wake's narrative ------------------------------------------------------------------


class Fact(Model):
    """One thing that happened in a wake, as its reader may know it: a ref to cite, its
    kind, a title and the figures it states. Never the truth behind it."""

    ref: str = Field(min_length=1, max_length=80)
    kind: str = Field(max_length=60)
    title: str = Field(default="", max_length=120)
    figures: tuple[str, ...] = ()


class Brief(Model):
    """One narrative call: the news for every seat, or one seat's own account."""

    audience: Literal["public", "private"]
    reader: str = Field(default="", max_length=120)
    """The seat's person and office for an account; empty for the news."""
    channels: tuple[str, ...] = ()
    facts: tuple[Fact, ...] = ()

    @property
    def refs(self) -> frozenset[str]:
        return frozenset(f.ref for f in self.facts)


class Draft(Model):
    """A narrative writer's reply: the text, the refs it rests on, what the call cost."""

    text: str
    sources: tuple[str, ...] = ()
    cost: CallCost | None = None


class NarrativeWriter(Protocol):
    """One brief in, one draft out. Takes a brief only; never a ``State`` or a view."""

    max_usd: float

    def write(self, brief: Brief) -> Draft: ...


NARRATIVE_SYSTEM = (
    "You write one block of a turn-based historical game's wake narrative, in period "
    "prose. The brief says who reads it: 'public' is the news every player reads; "
    "'private' is one player's own account, addressed to the reader named. Use only the "
    "facts given. State no figure a fact does not state. Cite the refs of the facts you "
    "use in 'sources', and no other ref. Under 250 words."
)
NARRATIVE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "text": {"type": "string"},
        "sources": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["text", "sources"],
    "additionalProperties": False,
}


def narrative_prompt(brief: Brief) -> str:
    return json.dumps(brief.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)


def narrative_prompt_version() -> str:
    digest = hashlib.sha256((NARRATIVE_SYSTEM + json.dumps(NARRATIVE_SCHEMA)).encode())
    return "wake_narrative=" + digest.hexdigest()[:12]


@dataclass
class ClaudeNarrativeWriter:
    """One call per brief through ``Transport``. Sends the brief and nothing else."""

    transport: Transport
    model: str = PROSE_MODEL
    max_usd: float = 0.10
    requests: list[Request] = field(default_factory=list)

    def request(self, brief: Brief) -> Request:
        if not isinstance(brief, Brief):
            raise TypeError(f"a narrative writer takes a Brief, not {type(brief).__name__}")
        return Request(
            call_class="prose",
            model=self.model,
            system=NARRATIVE_SYSTEM,
            prompt=narrative_prompt(brief),
            schema=NARRATIVE_SCHEMA,
            max_usd=self.max_usd,
        )

    def write(self, brief: Brief) -> Draft:
        req = self.request(brief)
        self.requests.append(req)
        reply = self.transport.call(req)
        out = reply.output if isinstance(reply.output, dict) else {}
        text = out.get("text")
        sources = out.get("sources")
        return Draft(
            text=text.strip() if isinstance(text, str) else "",
            sources=tuple(str(s) for s in sources) if isinstance(sources, list) else (),
            cost=reply.cost("prose"),
        )


__all__ = [
    "NARRATIVE_SYSTEM",
    "PROSE_MODEL",
    "PROSE_SCHEMA",
    "Author",
    "Brief",
    "ClaudeNarrativeWriter",
    "ClaudeProseWriter",
    "Draft",
    "Fact",
    "NarrativeWriter",
    "ProseWriter",
    "Rejected",
    "TemplateProseWriter",
    "Written",
    "accepted",
    "author_of",
    "narrative_prompt",
    "narrative_prompt_version",
    "prose_prompt",
    "prose_prompt_version",
    "template_prose",
]
