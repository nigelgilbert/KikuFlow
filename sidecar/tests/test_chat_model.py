import pytest

from kiku import load_model
from kiku_sidecar import chat_model
from kiku_sidecar.chat_model import Messages, MLXModel, load_once


class FakeTokenizer:
    """A tokenizer whose chat is each message on a line, and whose tokens are words."""

    def apply_chat_template(
        self, messages: Messages, add_generation_prompt: bool, tokenize: bool
    ) -> str:
        return "\n".join(f"{m['role']}: {m['content']}" for m in messages)

    def encode(self, text: str, add_special_tokens: bool = True) -> list[str]:
        return text.split()


@pytest.fixture
def loads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Return the names mlx-lm was asked to load, with the load faked and the cache empty."""
    names: list[str] = []

    def load(name: str) -> tuple[str, FakeTokenizer]:
        names.append(name)
        return f"weights of {name}", FakeTokenizer()

    monkeypatch.setattr(chat_model, "load", load)
    load_once.cache_clear()
    return names


def test_plugins_that_name_one_model_share_it(loads: list[str]):
    first = load_model("some/model")
    second = load_model("some/model", engine="mlx")
    assert first is second
    assert loads == ["some/model"]


def test_another_name_is_another_model(loads: list[str]):
    assert load_model("some/model") is not load_model("other/model")
    assert loads == ["some/model", "other/model"]


def test_unknown_engine_fails(loads: list[str]):
    with pytest.raises(ValueError, match="unknown engine 'llama_cpp'"):
        load_model("some/model", engine="llama_cpp")  # pyright: ignore[reportArgumentType]
    assert loads == []


def test_failed_load_is_tried_again(monkeypatch: pytest.MonkeyPatch, loads: list[str]):
    def missing(name: str) -> None:
        raise FileNotFoundError(name)

    with monkeypatch.context() as patch:
        patch.setattr(chat_model, "load", missing)
        with pytest.raises(FileNotFoundError):
            load_model("some/model")
    assert isinstance(load_model("some/model"), MLXModel)


@pytest.fixture
def generated(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], int, list[str] | None]]:
    """Return what each generate call was given: its tokens, its token limit and its state."""
    calls = []

    def state_after(model: str, tokens: list[str]) -> list[str]:
        return [f"{model} after {' '.join(tokens)}"]

    def generate(
        model: str,
        tokenizer: FakeTokenizer,
        tokens: list[str],
        max_tokens: int,
        prompt_cache: list[str] | None,
    ) -> str:
        calls.append((tokens, max_tokens, prompt_cache))
        if prompt_cache is not None:
            prompt_cache.extend(tokens)
        return " a reply\n"

    monkeypatch.setattr(chat_model, "state_after", state_after)
    monkeypatch.setattr(chat_model, "generate", generate)
    return calls


def test_prompt_reads_the_text_after_the_saved_prefix(loads: list[str], generated: list):
    model = load_model("some/model")
    reply = model.prompt("Be brief.", "three words here", (("hi", "hello"),))
    assert reply == "a reply"
    prefix = "system: Be brief. user: hi assistant: hello user:"
    state = [f"weights of some/model after {prefix}"]
    assert generated == [
        (["three", "words", "here"], 4 * 3 + 64, state + ["three", "words", "here"])
    ]


def test_each_prompt_starts_from_the_same_saved_state(
    monkeypatch: pytest.MonkeyPatch, loads: list[str], generated: list
):
    model = load_model("some/model")
    model.prompt("Be brief.", "one")
    monkeypatch.delattr(chat_model, "state_after")
    model.prompt("Be brief.", "two")
    state = ["weights of some/model after system: Be brief. user:"]
    assert generated == [(["one"], 4 + 64, state + ["one"]), (["two"], 4 + 64, state + ["two"])]


def test_chat_that_does_not_start_with_the_prefix_is_read_whole(
    monkeypatch: pytest.MonkeyPatch, loads: list[str], generated: list
):
    def joined_to_the_text(self: FakeTokenizer, text: str, add_special_tokens: bool = True):
        return text.replace("user: join", "user:join").split()

    monkeypatch.setattr(FakeTokenizer, "encode", joined_to_the_text)
    model = load_model("some/model")
    model.prompt("Be brief.", "join me")
    assert generated == [(["system:", "Be", "brief.", "user:join", "me"], 4 * 2 + 64, None)]
