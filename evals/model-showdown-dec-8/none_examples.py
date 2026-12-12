"""Run Coder 7B over the Mac command suite and its held-out probes, once per set of none examples.

    sidecar/.venv/bin/python evals/model-showdown-dec-8/none_examples.py

Each arm adds none examples to the hook's seven. Its replies go to results/mac_commands/ and
results/mac_commands_probes/, one JSON object per line. No reply is run.
"""

import json
from pathlib import Path

from kiku_sidecar.chat_model import Examples, chat_messages
from mlx_lm import load
from run import reply_to, weights_gb
from variants import MAC_COMMANDS

HERE = Path(__file__).parent
MODEL = "mlx-community/Qwen2.5-Coder-7B-Instruct-4bit"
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
    model, tokenizer = load(MODEL)[:2]
    about = {"model": MODEL, "weights_gb": weights_gb(MODEL)}
    for arm, examples in ARMS.items():
        for suite in SUITES:
            items = json.loads((HERE / "suites" / f"{suite}.json").read_text())["items"]
            rows = []
            for n, item in enumerate(items):
                messages = chat_messages(MAC_COMMANDS["PARSE"], item["text"], examples)
                chat = tokenizer.apply_chat_template(
                    messages, add_generation_prompt=True, tokenize=False
                )
                max_tokens = 4 * len(tokenizer.encode(item["text"])) + 64
                result = reply_to(model, tokenizer, chat, max_tokens, "G")
                tags = {"task": suite, "variant": arm, "sampler": "G", "thinking": "off", "seed": 0}
                rows.append({**about, **tags, "id": f"{suite}#{n}", **item, **result})
            path = HERE / "results" / suite / f"{MODEL.split('/')[-1]}__{arm}__G__off.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            print(f"{path.name}: {len(rows)} replies", flush=True)


if __name__ == "__main__":
    main()
