"""The provider port — the only files in the repo allowed to touch a vendor SDK.

The harness (``check_llm_accounting_chokepoint``) fails any module outside this package
that imports ``anthropic`` or ``openai``, so a new consumer cannot reach a provider
directly and spend outside the ``llm_cost_events`` ledger.

Two verbs:

- **structured** — a bounded one-shot call with a schema and no tools (the swim-report
  parse, the shoe pick). Both providers do this natively and almost identically:
  ``messages.parse`` and ``responses.parse`` each take a Pydantic model, constrain
  generation to it, and hand back a validated instance. ``anthropic.py`` and
  ``openai.py`` are its drivers.
- **turn** — ONE Messages API request with tools attached: the model's next turn of a
  conversation, its content blocks returned exactly as the API sent them. It exists for
  one caller, the data-quiz eval (``scripts/eval/data_quiz.py``), which measures whether
  Claude finds an athlete's data with traen's read tools: that needs the tool loop the
  athlete's own Claude runs, and the structured verb has no tools by construction. The
  caller drives the loop (runs each ``tool_use``, appends the results, asks again), so
  there is no agent harness here and nothing is sent that the caller did not write.
  Anthropic only: the eval measures Claude (:func:`get_turn_driver`).
- **chat** — ONE streamed Messages API request of the in-app coach chat (``traen.chat``, D298): the
  request is the chat's own, written whole by ``traen.chat.request`` (its cache breakpoints, a
  ``compaction`` block or parameter, thinking settings, beta names), because a chat thread is
  Anthropic's wire format by design and is stored verbatim. The check of the chat's weekly review sends
  its tool rounds the same way (``traen.chat.check``). The driver streams it, hands each block's
  start, text and progress note to the caller as it comes, stops when asked, and returns the content
  blocks exactly as the API sent them. Anthropic only (:func:`get_chat_driver`).

Nothing here imports the tool registry, so the model calls the app makes load no tool
code — not at import, and not when it resolves its driver
(``tests/traen/llm/test_structured_port.py``); a turn's tools arrive as plain
definitions.

The spec objects are typed on what traen needs, not on the union of both SDKs. Anything
a provider offers that traen does not use does not appear here — a leak shows up as a
new field nobody can justify.
"""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from traen.llm.events import TokenUsage
from traen.llm.models import Effort, ModelSpec, Provider


class StructuredSpec(BaseModel):
    """One bounded, schema-constrained request."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    model: ModelSpec
    effort: Effort
    system: str
    prompt: str
    # The Pydantic model class generation is constrained to. Not an instance and not a
    # schema dict: each SDK wants the class and derives its own schema from it.
    output_format: type[BaseModel]
    max_tokens: int
    # Which calls share this one's prompt prefix, in traen's terms: the consumer label,
    # which the bounded chokepoint (``accounting.tracked_message``) sets. The Responses
    # dialect sends it as ``prompt_cache_key`` (``openai.prompt_cache_key``).
    cache_group: str | None = None


class StructuredResult(BaseModel):
    """A validated instance plus what it cost and which model actually served it."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    # The validated ``output_format`` instance, or None when the model produced no
    # structured output (a refusal, or a stop before the object closed).
    parsed: Any = None
    model: str  # the wire id that actually served, as the provider names it
    usage: TokenUsage | None = None
    stop_reason: str | None = None
    # The reply hit the output ceiling before the object closed. Each vendor spells
    # it differently (Anthropic `max_tokens`, the Responses dialect `incomplete` +
    # `max_output_tokens`), and a reasoning model pays for its hidden reasoning out
    # of that same ceiling — so this is "the budget ran dry", which a caller must be
    # able to tell apart from "the model produced nothing usable".
    truncated: bool = False
    # Set when the provider declined on safety grounds rather than failing, by every driver
    # (Anthropic's has no text, only the word "refused"), and ``parsed`` is then None. Distinct
    # from an error: the call succeeded, the model said no.
    refusal: str | None = None


class StructuredDriver(Protocol):
    async def parse(self, spec: StructuredSpec, *, client: Any = None) -> StructuredResult: ...


def get_structured_driver(provider: Provider) -> StructuredDriver:
    """The driver for ``provider``. Imported lazily so one vendor's SDK is never a hard
    import cost (or a hard failure) for a deployment that only uses the other."""
    if provider == Provider.ANTHROPIC:
        from traen.llm.drivers.anthropic import AnthropicStructuredDriver

        return AnthropicStructuredDriver()
    if provider == Provider.OPENAI:
        from traen.llm.drivers.openai import OpenAIStructuredDriver

        return OpenAIStructuredDriver()
    raise ValueError(f"no structured driver for provider {provider!r}")


class TurnSpec(BaseModel):
    """One request of a tool loop: the conversation so far and the tools the model may call.

    The messages, tools and returned blocks stay the Messages API's own dicts, not Pydantic models, on
    purpose: an assistant turn must go back byte for byte (a thinking block's signature included), and
    a model of each block kind would re-serialize what the API asks to receive unchanged. The boundary
    that is typed is the spec and the result around them.
    """

    model_config = ConfigDict(frozen=True)

    model: ModelSpec
    effort: Effort
    system: str
    # Messages API message dicts, oldest first, as the caller sends them: an assistant turn is
    # its content as ``TurnResult.content`` returned it (thinking blocks included, which the API
    # requires back unchanged), a user turn its text or its ``tool_result`` blocks. The last
    # message is the user's (the question, or the results of the turn before).
    messages: list[dict[str, Any]]
    # Tool definitions as the Messages API takes them: ``{name, description, input_schema}``.
    tools: list[dict[str, Any]]
    max_tokens: int
    # Which calls share this one's prompt prefix, in traen's terms: the consumer label
    # (``accounting.tracked_turn`` sets it). The Anthropic driver caches by breakpoints and
    # does not send it.
    cache_group: str | None = None


class TurnResult(BaseModel):
    """The model's turn: its content blocks as the API returned them, and what it cost."""

    # Each content block as a plain dict, exactly as the API returned it (``type`` first:
    # ``thinking``, ``text``, ``tool_use``, ...), so the caller can send the assistant turn back
    # unchanged and read its ``tool_use`` blocks.
    content: list[dict[str, Any]]
    stop_reason: str | None = None
    model: str  # the wire id that actually served, as the provider names it
    usage: TokenUsage | None = None
    # The turn hit ``max_tokens``: its last block may be cut off mid-way, a ``tool_use`` among
    # them, so a caller treats it as a failure rather than a turn to act on.
    truncated: bool = False


class TurnDriver(Protocol):
    async def turn(self, spec: TurnSpec, *, client: Any = None) -> TurnResult: ...


def get_turn_driver(provider: Provider) -> TurnDriver:
    """The turn driver for ``provider``: Anthropic's Messages API, the only one. The one caller
    measures Claude with traen's tools, so a second vendor's tool loop would be code nobody runs;
    any other provider is refused by name rather than served by a dialect nobody tested."""
    if provider == Provider.ANTHROPIC:
        from traen.llm.drivers.anthropic import AnthropicTurnDriver

        return AnthropicTurnDriver()
    raise ValueError(f"no turn driver for provider {provider!r}: the tool loop runs on Anthropic only")


class ChatSpec(BaseModel):
    """One streamed request of the coach chat: the model, the beta names, and every other field of the
    request as the Messages API takes it (``system``, ``tools``, ``messages``, ``max_tokens``, ``thinking``,
    ``output_config``, ``cache_control``, ``compaction``, ...). The dicts stay the API's own (``TurnSpec``)."""

    model_config = ConfigDict(frozen=True)

    model: ModelSpec
    betas: tuple[str, ...] = ()
    request: dict[str, Any]


class ChatResult(BaseModel):
    """What one chat request produced. ``content`` is every block as the API returned it when the stream
    ended; when ``stopped`` (the caller asked mid-stream) it is the blocks that had finished, and
    ``partial_text`` the text the reader had already seen of a text block that had not."""

    content: list[dict[str, Any]]
    stop_reason: str | None = None
    model: str
    usage: TokenUsage | None = None
    stopped: bool = False
    partial_text: str = ""


class ChatCallFailed(Exception):  # noqa: N818 (a failure, not a bug: the turn is retried)
    """A chat request that did not finish: the provider was unreachable, overloaded or refused the request.
    ``code`` is a short stable word (``overloaded``, ``rate_limited``, ``refused_request``, ``unavailable``);
    the provider's own message is not kept (it can quote the request). ``usage`` is what a request that failed
    mid-stream had already reported (its input is billed), so the ledger still counts it; None before that."""

    def __init__(self, code: str, status: int | None = None, *, usage: TokenUsage | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.usage = usage


class ChatDriver(Protocol):
    async def stream(self, spec: ChatSpec, *, on_event: Any, stop: Any, client: Any = None) -> ChatResult: ...


def get_chat_driver(provider: Provider) -> ChatDriver:
    """The chat driver: Anthropic's Messages API, streamed. The chat's stored thread is that API's own
    format, so no other provider can serve it."""
    if provider == Provider.ANTHROPIC:
        from traen.llm.drivers.anthropic import AnthropicChatDriver

        return AnthropicChatDriver()
    raise ValueError(f"no chat driver for provider {provider!r}: the coach chat runs on Anthropic only")


def stored_usage(provider: Provider, detail: dict) -> TokenUsage | None:
    """A ledger row's stored usage payload (``detail``) read again as its driver reads a reply's, for
    ``traen chat reprice``. Anthropic only: no other provider serves the chat."""
    if provider == Provider.ANTHROPIC:
        from traen.llm.drivers.anthropic import usage_from_detail

        return usage_from_detail(detail)
    raise ValueError(f"no stored usage reader for provider {provider!r}")
