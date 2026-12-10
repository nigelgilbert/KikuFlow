"""The chat models that plugins bring: one copy of each, shared by every plugin that names it."""

from copy import deepcopy
from functools import cache, lru_cache
from os.path import commonprefix
from typing import Any, Literal, NamedTuple

import mlx.core as mx
import mlx.nn as nn
from mlx_lm import generate, load
from mlx_lm.models.cache import make_prompt_cache

type Engine = Literal["mlx"]
type Examples = tuple[tuple[str, str], ...]
type Messages = list[dict[str, str]]
type State = list[Any]

# Each kept prefix holds the model's state for its tokens, about 30 MB for 335 tokens on a 7B.
KEPT_PREFIXES = 8
# mlx-lm's generate reads a prompt this many tokens at a time, which bounds the memory of one read.
TOKENS_PER_READ = 2048


def chat_messages(system: str, text: str, examples: Examples) -> Messages:
    """Return the chat for `text`: the system prompt, each example, then `text`."""
    messages = [{"role": "system", "content": system}]
    for said, reply in examples:
        messages.append({"role": "user", "content": said})
        messages.append({"role": "assistant", "content": reply})
    messages.append({"role": "user", "content": text})
    return messages


class Model:
    """A chat model that a plugin prompts. Each engine has its own subclass."""

    def prompt(self, system: str, text: str, examples: Examples = ()) -> str:
        """Return the model's reply to `text` under the system prompt.

        Each example is a pair, what a user said and the reply to give, shown to the model first.
        """
        raise NotImplementedError


class MLXModel(Model):
    """A chat model that mlx-lm runs, from a Hugging Face repo or a local folder."""

    def __init__(self, name: str) -> None:
        self.model, self.tokenizer = load(name)[:2]

    def chat_tokens(self, system: str, text: str, examples: Examples) -> list[int]:
        """Return the tokens of the chat for `text`, up to where the reply starts."""
        messages = chat_messages(system, text, examples)
        chat = self.tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=False
        )
        # generate makes the same check when it is given the chat as a string.
        bos = self.tokenizer.bos_token
        add_special_tokens = bos is None or not chat.startswith(bos)
        return self.tokenizer.encode(chat, add_special_tokens=add_special_tokens)

    def prompt(self, system: str, text: str, examples: Examples = ()) -> str:
        tokens = self.chat_tokens(system, text, examples)
        prefix = read_prefix(self, system, examples)
        state = None
        starts_with_prefix = tokens[: len(prefix.tokens)] == prefix.tokens
        if starts_with_prefix:
            # generate adds the tokens it reads to the state it is given.
            state = deepcopy(prefix.state)
            tokens = tokens[len(prefix.tokens) :]
        # Room for a reply that expands the text, but a runaway generation still stops.
        max_tokens = 4 * len(self.tokenizer.encode(text)) + 64
        reply = generate(
            self.model, self.tokenizer, tokens, max_tokens=max_tokens, prompt_cache=state
        )
        return reply.strip()


class Prefix(NamedTuple):
    """The tokens that start every chat of one hook, and the model's state after reading them."""

    tokens: list[int]
    state: State


def state_after(model: nn.Module, tokens: list[int]) -> State:
    """Return the model's state after it reads the tokens.

    With no tokens the model is not called, and the state is a new one.
    """
    state = make_prompt_cache(model)
    for start in range(0, len(tokens), TOKENS_PER_READ):
        chunk = tokens[start : start + TOKENS_PER_READ]
        batch = mx.array(chunk)[None]
        model(batch, cache=state)
        mx.eval([layer.state for layer in state])
    return state


@lru_cache(maxsize=KEPT_PREFIXES)
def read_prefix(model: MLXModel, system: str, examples: Examples) -> Prefix:
    """Return the prefix of every chat under `system` and `examples`, read by the model once.

    A later prompt starts from the saved state, so the model reads only the text.
    """
    one_chat = model.chat_tokens(system, "a", examples)
    another_chat = model.chat_tokens(system, "b", examples)
    shared = commonprefix([one_chat, another_chat])
    tokens = list(shared)
    return Prefix(tokens, state_after(model.model, tokens))


@cache
def load_once(engine: Engine, name: str) -> Model:
    """Return the model `name` on `engine`, the same one for every call.

    A load that fails is not kept, so the next call tries again.
    """
    match engine:
        case "mlx":
            return MLXModel(name)
        case _:
            raise ValueError(f"unknown engine {engine!r}; expected 'mlx'")


def load_model(name: str, engine: Engine = "mlx") -> Model:
    """Return the chat model `name`, loaded once however many plugins ask for it.

    `name` is whatever the engine loads. For "mlx" that is a Hugging Face repo or a local folder.
    """
    return load_once(engine, name)
