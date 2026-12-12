"""Run a model over the Mac command suite and its held-out probes, once per set of none examples.

    sidecar/.venv/bin/python evals/model-showdown-dec-8/none_examples.py
    sidecar/.venv/bin/python evals/model-showdown-dec-8/none_examples.py \\
        --model mlx-community/Qwen3-4B-Instruct-2507-4bit shipped

Each arm is a name in ARMS and adds none examples to the hook's seven. With no arm named, every
arm runs. The model defaults to Coder 7B. Its replies go to results/mac_commands/ and
results/mac_commands_probes/, one JSON object per line. No reply is run.
"""

import argparse
import json
import time
from pathlib import Path

from kiku_sidecar.chat_model import Examples, chat_messages
from mlx_lm import load
from run import WARM_UPS, reply_to, weights_gb
from variants import MAC_COMMANDS

HERE = Path(__file__).parent
CODER_7B = "mlx-community/Qwen2.5-Coder-7B-Instruct-4bit"
SUITES = ("mac_commands", "mac_commands_probes")
SHIPPED: Examples = MAC_COMMANDS["EXAMPLES"]
# A command word in a sentence that asks for nothing.
MENTION = ("Mac, the dark mode toggle is hard to find.", "none")
# Open or close as an ordinary verb.
VERB = ("Mac, we should close on a high note.", "none")
# A command near the list and off it.
NEAR = ("Macintosh, make the screen a bit dimmer.", "none")
ARMS: dict[str, Examples] = {
    "shipped": SHIPPED,
    "mention": (*SHIPPED, MENTION),
    "verb": (*SHIPPED, VERB),
    "near": (*SHIPPED, NEAR),
    "mention-verb": (*SHIPPED, MENTION, VERB),
    "all-three": (*SHIPPED, MENTION, VERB, NEAR),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("arms", nargs="*", choices=ARMS, help="every arm, when none is named")
    parser.add_argument("--model", default=CODER_7B, help="a Hugging Face repo that mlx-lm loads")
    args = parser.parse_args()

    start = time.perf_counter()
    model, tokenizer = load(args.model)[:2]
    load_s = round(time.perf_counter() - start, 1)
    about = {"model": args.model, "weights_gb": weights_gb(args.model), "load_s": load_s}
    for arm in args.arms or ARMS:
        for suite in SUITES:
            path = HERE / "results" / suite / f"{args.model.split('/')[-1]}__{arm}__G__off.jsonl"
            if path.exists():
                print(f"{path.name}: already saved", flush=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            items = json.loads((HERE / "suites" / f"{suite}.json").read_text())["items"]
            warm_ups = [(None, item) for item in items[:WARM_UPS]]
            rows = []
            for n, item in warm_ups + list(enumerate(items)):
                messages = chat_messages(MAC_COMMANDS["PARSE"], item["text"], ARMS[arm])
                chat = tokenizer.apply_chat_template(
                    messages, add_generation_prompt=True, tokenize=False
                )
                max_tokens = 4 * len(tokenizer.encode(item["text"])) + 64
                result = reply_to(model, tokenizer, chat, max_tokens, "G")
                if n is None:
                    continue
                tags = {"task": suite, "variant": arm, "sampler": "G", "thinking": "off", "seed": 0}
                rows.append({**about, **tags, "id": f"{suite}#{n}", **item, **result})
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            print(f"{path.name}: {len(rows)} replies", flush=True)


if __name__ == "__main__":
    main()
