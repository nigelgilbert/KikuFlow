"""Run Coder 7B over the terminal suite and the held-out probes, once per example set.

    sidecar/.venv/bin/python evals/model-showdown-dec-8/example_sets.py only-ps drop-ps

Each arm is a name in ARMS. Its replies go to results/terminal/ and results/terminal_probes/,
one JSON object per line, with the fields run.py writes except prompt_tail. No reply is executed.
"""

import argparse
import json
import time
from collections.abc import Iterator
from pathlib import Path

from kiku_sidecar.chat_model import Examples, chat_messages
from mlx_lm import load
from run import WARM_UPS, reply_to, weights_gb
from variants import MACOS_EXAMPLES, TERMINAL

HERE = Path(__file__).parent
MODEL = "mlx-community/Qwen2.5-Coder-7B-Instruct-4bit"
SUITES = ("terminal", "terminal_probes")
# A short name for each of the ten examples, in the order MACOS_EXAMPLES lists them.
KEYS = ("du", "ps", "sed", "pbcopy", "loop", "stat", "open", "curl", "sips", "git")
TEN = dict(zip(KEYS, MACOS_EXAMPLES, strict=True))
KILLALL = ("restart the Dock.", "killall Dock")
PKILL_EXACT = ("stop the caffeinate process.", "pkill -x caffeinate")
NODE_PIN = ("shut down everything node is running.", "killall node")
NAME_RULE = " Match a process by its name."


def chosen(*keys: str) -> Examples:
    """Return the examples with these short names, in the order given."""
    return tuple(TEN[key] for key in keys)


def without(key: str) -> Examples:
    """Return the ten examples with one left out."""
    return tuple(example for name, example in TEN.items() if name != key)


def swapped(key: str, example: tuple[str, str]) -> Examples:
    """Return the ten examples with one replaced in its position."""
    return tuple(example if name == key else kept for name, kept in TEN.items())


ARMS: dict[str, Examples] = {
    "none": (),
    "ten": MACOS_EXAMPLES,
    **{f"only-{key}": chosen(key) for key in KEYS},
    **{f"drop-{key}": without(key) for key in KEYS},
    "only-killall": (KILLALL,),
    "reversed-ten": MACOS_EXAMPLES[::-1],
    "last-killall": (*MACOS_EXAMPLES, KILLALL),
    "first-killall": (KILLALL, *MACOS_EXAMPLES),
    "swap-curl-for-killall": swapped("curl", KILLALL),
    "last-pkill-exact": (*MACOS_EXAMPLES, PKILL_EXACT),
    "six": (TEN["open"], KILLALL, *chosen("sed", "ps", "loop", "du")),
    "last-node-pin": (*MACOS_EXAMPLES, NODE_PIN),
    "swap-curl-for-node-pin": swapped("curl", NODE_PIN),
    "rule-in-prompt": MACOS_EXAMPLES,
    "printf-clipboard": tuple(
        ("copy the current folder path to the clipboard.", 'printf %s "$PWD" | pbcopy')
        if example == TEN["pbcopy"]
        else example
        for example in swapped("curl", NODE_PIN)
    ),
}
# Arms whose system prompt gains a sentence.
RULES = {"rule-in-prompt": NAME_RULE}


def suite_prompts(suite: str) -> Iterator[tuple[str, str]]:
    """Yield each prompt of the suite as (prompt id, text)."""
    requests = json.loads((HERE / "suites" / f"{suite}.json").read_text())["requests"]
    for request in requests:
        for n, text in enumerate(request["phrasings"]):
            yield f"{request['id']}#{n}", text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("arms", nargs="+", choices=ARMS)
    args = parser.parse_args()

    start = time.perf_counter()
    model, tokenizer = load(MODEL)[:2]
    load_s = round(time.perf_counter() - start, 1)
    about = {"model": MODEL, "weights_gb": weights_gb(MODEL), "load_s": load_s}
    for arm in args.arms:
        system = TERMINAL["PROMPT"] + RULES.get(arm, "")
        for suite in SUITES:
            path = HERE / "results" / suite / f"{MODEL.split('/')[-1]}__{arm}__G__off.jsonl"
            if path.exists():
                print(f"{path.name}: already saved", flush=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            prompts = list(suite_prompts(suite))
            warm_ups = [(None, text) for _, text in prompts[:WARM_UPS]]
            rows = []
            for prompt_id, text in warm_ups + prompts:
                messages = chat_messages(system, text, ARMS[arm])
                chat = tokenizer.apply_chat_template(
                    messages, add_generation_prompt=True, tokenize=False, enable_thinking=False
                )
                # The hook's own limit.
                max_tokens = 4 * len(tokenizer.encode(text)) + 64
                result = reply_to(model, tokenizer, chat, max_tokens, "G")
                if prompt_id is None:
                    continue
                tags = {"task": suite, "variant": arm, "sampler": "G", "thinking": "off", "seed": 0}
                rows.append({**about, **tags, "id": prompt_id, "text": text, **result})
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            print(f"{path.name}: {len(rows)} replies", flush=True)


if __name__ == "__main__":
    main()
