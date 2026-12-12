"""Run one model over hook suites and save every raw reply. No reply is executed.

    sidecar/.venv/bin/python evals/model-showdown-dec-8/run.py \\
        mlx-community/Qwen3.5-4B-4bit terminal:P0 mac_commands:H0

Each cell is task:variant. Its replies go to results/<task>/, one JSON object per line.
"""

import argparse
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import mlx.core as mx
from huggingface_hub import snapshot_download
from kiku_sidecar.chat_model import chat_messages
from mlx_lm import load, stream_generate
from mlx_lm.sample_utils import make_logits_processors, make_sampler
from variants import VARIANTS

HERE = Path(__file__).parent
WARM_UPS = 2
# Each sampler by name, as (make_sampler arguments, make_logits_processors arguments).
SAMPLERS: dict[str, tuple[dict[str, float], dict[str, float]]] = {
    "G": ({}, {}),
    "S1": ({"temp": 0.7, "top_p": 0.8, "top_k": 20}, {}),
    "S2": ({"temp": 0.7, "top_p": 0.8, "top_k": 20}, {"presence_penalty": 1.5}),
    "R": ({}, {"repetition_penalty": 1.1}),
    "T": ({"temp": 0.6, "top_p": 0.95, "top_k": 20}, {}),
}
THINKING = {"off": False, "on": True, "unset": None}
# Greedy decoding arms that keep a code fence out of the reply. Each is also a --sampler name.
BAN_FIRST = "B1"
BAN_FENCE = "BA"
OPEN_FENCE = "ZF"
SAMPLERS |= dict.fromkeys((BAN_FIRST, BAN_FENCE, OPEN_FENCE), ({}, {}))
FENCE_START = "```zsh\n"


def suite_prompts(task: str) -> Iterator[tuple[str, str]]:
    """Yield each prompt of the task's suite as (prompt id, text)."""
    suite = json.loads((HERE / "suites" / f"{task}.json").read_text())
    if task == "terminal":
        for request in suite["requests"]:
            for n, text in enumerate(request["phrasings"]):
                yield f"{request['id']}#{n}", text
    else:
        for n, item in enumerate(suite["items"]):
            yield f"{task}#{n}", item["text"]


def weights_gb(repo: str) -> float:
    """Return the size of the repo's weight files, in GB."""
    snapshot = Path(snapshot_download(repo))
    sizes = [f.stat().st_size for f in snapshot.glob("*.safetensors")]
    return round(sum(sizes) / 1e9, 2)


def backtick_tokens(tokenizer: Any) -> tuple[list[int], list[int]]:
    """Return the ids of tokens that start with a backtick, and of those that hold two in a row."""
    openers = []
    doubles = []
    for token, token_id in tokenizer.get_vocab().items():
        text = tokenizer.convert_tokens_to_string([token])
        if text.lstrip().startswith("`"):
            openers.append(token_id)
        if "``" in text:
            doubles.append(token_id)
    return openers, doubles


def prompt_token_count(tokenizer: Any, chat: str) -> int:
    """Return how many tokens stream_generate encodes the rendered chat to."""
    # stream_generate adds special tokens unless the chat starts with the BOS token.
    bos = tokenizer.bos_token
    add_special_tokens = bos is None or not chat.startswith(bos)
    return len(tokenizer.encode(chat, add_special_tokens=add_special_tokens))


def ban(banned: list[int], prompt_tokens: int | None) -> Any:
    """Return a logits processor that rules the tokens out, at the reply's first token or at all."""
    ids = mx.array(banned)

    def without_banned(tokens: mx.array, logits: mx.array) -> mx.array:
        # mlx-lm passes the prompt and the reply so far, so the first step sees the prompt alone.
        if prompt_tokens is not None and len(tokens) > prompt_tokens:
            return logits
        logits[:, ids] = -mx.inf
        return logits

    return without_banned


def reply_to(model: Any, tokenizer: Any, chat: str, max_tokens: int, sampler: str) -> dict:
    """Return the model's reply to the rendered chat, with its timing and token counts."""
    sampler_args, processor_args = SAMPLERS[sampler]
    processors = make_logits_processors(**processor_args)
    stops = set(tokenizer.eos_token_ids)
    if sampler in (BAN_FIRST, BAN_FENCE):
        openers, doubles = backtick_tokens(tokenizer)
        if sampler == BAN_FIRST:
            without_backticks = ban(openers, prompt_token_count(tokenizer, chat))
        else:
            without_backticks = ban(doubles, None)
        processors.append(without_backticks)
    if sampler == OPEN_FENCE:
        # The reply starts inside a fence and the closing fence ends it.
        chat += FENCE_START
        tokenizer.eos_token_ids = stops | {tokenizer.encode("```")[-1]}
    pieces = []
    start = time.perf_counter()
    for response in stream_generate(
        model,
        tokenizer,
        chat,
        max_tokens=max_tokens,
        sampler=make_sampler(**sampler_args),
        logits_processors=processors,
    ):
        pieces.append(response.text)
    elapsed = time.perf_counter() - start
    tokenizer.eos_token_ids = stops
    return {
        "reply": "".join(pieces),
        "ms": round(elapsed * 1000),
        "prompt_tokens": response.prompt_tokens,
        "generation_tokens": response.generation_tokens,
        "finish_reason": response.finish_reason,
        "peak_gb": round(response.peak_memory, 2),
    }


def run_cell(model: Any, tokenizer: Any, cell: str, args: argparse.Namespace, about: dict) -> None:
    """Write the cell's replies, one line per prompt and seed, unless they are already saved."""
    task, variant = cell.split(":")
    system, examples = VARIANTS[task][variant]
    name = "__".join([args.model.split("/")[-1], variant, args.sampler, args.thinking])
    path = HERE / "results" / task / f"{name}.jsonl"
    if path.exists() and not args.force:
        print(f"{path.name}: already saved")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    enable_thinking = THINKING[args.thinking]
    template_args = {} if enable_thinking is None else {"enable_thinking": enable_thinking}
    prompts = list(suite_prompts(task))
    warm_ups = [(None, text) for _, text in prompts[:WARM_UPS]]
    rows = []
    for prompt_id, text in warm_ups + prompts:
        messages = chat_messages(system, text, examples)
        chat = tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=False, **template_args
        )
        # The hook's own limit, plus room for the thought when thinking is on.
        max_tokens = 4 * len(tokenizer.encode(text)) + 64 + args.thinking_tokens
        for seed in range(args.seeds):
            mx.random.seed(seed)
            result = reply_to(model, tokenizer, chat, max_tokens, args.sampler)
            if prompt_id is None:
                continue
            row = {
                **about,
                "task": task,
                "variant": variant,
                "sampler": args.sampler,
                "thinking": args.thinking,
                "seed": seed,
                "id": prompt_id,
                "text": text,
                "prompt_tail": chat[-40:],
                **result,
            }
            rows.append(row)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    print(f"{path.name}: {len(rows)} replies")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model", help="a Hugging Face repo that mlx-lm loads")
    parser.add_argument("cells", nargs="+", help="task:variant, such as terminal:P0")
    parser.add_argument("--sampler", choices=SAMPLERS, default="G")
    parser.add_argument("--thinking", choices=THINKING, default="off")
    parser.add_argument("--thinking-tokens", type=int, default=0)
    parser.add_argument("--seeds", type=int, default=1)
    parser.add_argument("--force", action="store_true", help="run cells that are already saved")
    args = parser.parse_args()

    start = time.perf_counter()
    model, tokenizer = load(args.model)[:2]
    load_s = round(time.perf_counter() - start, 1)
    about = {"model": args.model, "weights_gb": weights_gb(args.model), "load_s": load_s}
    for cell in args.cells:
        run_cell(model, tokenizer, cell, args, about)


if __name__ == "__main__":
    main()
