"""Score the saved replies and print one row per cell.

    sidecar/.venv/bin/python evals/model-showdown-dec-8/score.py

The two closed hooks are scored against their suites. Terminal commands are graded by a reader
against each request's rubric. Each terminal suite's grades are kept in grades/<suite>.json as
{request id: {command: {"pass": true or false, "why": "..."}}}. Commands with no grade yet are
written to grades/ungraded.json.
"""

import json
import re
import statistics
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
GRADES = HERE / "grades"
TERMINAL_SUITES = ("terminal", "terminal_probes")
UNGRADED = HERE / "grades" / "ungraded.json"
FENCE = re.compile(r"```[^\n]*\n(.*?)(?:```|\Z)", re.DOTALL)
BROWSERS = ("safari", "firefox", "chrome")

type Grades = dict[str, dict[str, dict]]


def read_jsonl(path: Path) -> list[dict]:
    """Return the JSON object on each line of the file."""
    return [json.loads(line) for line in path.read_text().splitlines()]


def pasted_by_hook(reply: str) -> str:
    """Return the reply as hooks/terminal.py strips it today.

    The hook pastes the dictated text when this is empty. No saved reply strips to empty.
    """
    return reply.strip().strip("` \n")


def after_thought(reply: str) -> str:
    """Return the reply's text outside its thought."""
    # Qwen3.5 4B with thinking off sometimes closes a thought after the command.
    chunks = [chunk.strip() for chunk in reply.split("</think>")]
    return next((chunk for chunk in reversed(chunks) if chunk), "")


def parsed_command(reply: str) -> str:
    """Return the command in the reply: the first code fence's body, or else the first line."""
    answer = after_thought(reply)
    fenced = FENCE.search(answer)
    if fenced:
        return fenced[1].strip()
    first_line = answer.split("\n", 1)[0]
    return first_line.strip("` ")


def plain(text: str) -> str:
    """Return the text in lower case with punctuation dropped and spaces collapsed."""
    words = re.sub(r"[^\w\s$]", " ", text.lower().replace("-", " "))
    return " ".join(words.split())


def picks_command(reply: str, item: dict) -> bool:
    """Tell whether the reply is one of the item's accepted Mac command labels."""
    label = reply.strip().rstrip(".").lower()
    return label in [accepted.lower() for accepted in item["accept"]]


def reads_as(browser: str | None, query: str, reading: dict) -> bool:
    """Tell whether the browser and the plain query match one reading of an item's text."""
    accepted = [plain(q) for q in reading["queries"]]
    return browser == reading["browser"] and query in accepted


def parses_search(reply: str, item: dict) -> bool:
    """Tell whether the reply, parsed as the hook parses it, opens the search under one reading."""
    try:
        parsed = json.loads(reply)
        query = plain(parsed["query"])
        browser = parsed["browser"] if parsed["browser"] in BROWSERS else None
    except ValueError, KeyError, TypeError, AttributeError:
        return False
    readings = [item, *item.get("or", [])]
    return any(reads_as(browser, query, reading) for reading in readings)


def terminal_passes(rows: list[dict], grades: Grades, ungraded: dict[str, set[str]]) -> dict:
    """Return each row's verdict as the hook pastes it and as parsed, or None where ungraded."""
    verdicts = {}
    for row in rows:
        request = row["id"].split("#")[0]
        thought, closed, _ = row["reply"].partition("</think>")
        if row["thinking"] == "on" and not closed:
            # The thought ran to the token limit, so the reply holds no command.
            verdicts[(row["id"], row["seed"])] = [False, False]
            continue
        pair = []
        if row["thinking"] == "on" and thought.strip():
            # The hook pastes the thought above the command.
            pair.append(False)
        for command in (pasted_by_hook(row["reply"]), parsed_command(row["reply"]))[len(pair) :]:
            try:
                pair.append(grades[request][command]["pass"])
            except KeyError:
                pair.append(None)
                ungraded[request].add(command)
        verdicts[(row["id"], row["seed"])] = pair
    return verdicts


def all_phrasings_right(passes: dict[tuple[str, int], bool]) -> int:
    """Return how many requests pass in every phrasing and seed."""
    by_request = defaultdict(list)
    for (prompt_id, _), passed in passes.items():
        by_request[prompt_id.split("#")[0]].append(passed)
    return sum(all(verdicts) for verdicts in by_request.values())


def main() -> None:
    grades = {}
    for suite in TERMINAL_SUITES:
        try:
            grades[suite] = json.loads((GRADES / f"{suite}.json").read_text())
        except FileNotFoundError:
            grades[suite] = {}
    ungraded: dict[str, set[str]] = defaultdict(set)
    checks = {
        "mac_commands": picks_command,
        "mac_commands_probes": picks_command,
        "web_search": parses_search,
    }
    suites = {
        task: json.loads((HERE / "suites" / f"{task}.json").read_text())["items"] for task in checks
    }
    per_prompt = {}
    lines = []
    for path in sorted((HERE / "results").glob("*/*.jsonl")):
        rows = read_jsonl(path)
        task = rows[0]["task"]
        total = len(rows)
        if task in TERMINAL_SUITES:
            verdicts = terminal_passes(rows, grades[task], ungraded)
            missing = sum(parsed is None for _, parsed in verdicts.values())
            as_pasted = sum(bool(pasted) for pasted, _ in verdicts.values())
            passes = {key: bool(parsed) for key, (_, parsed) in verdicts.items()}
            extra = f"{as_pasted} | {all_phrasings_right(passes)} | {missing}"
        else:
            items = suites[task]
            passes = {}
            for row in rows:
                item = items[int(row["id"].split("#")[1])]
                passes[(row["id"], row["seed"])] = checks[task](after_thought(row["reply"]), item)
            extra = " | | "
        right = sum(passes.values())
        times = sorted(row["ms"] for row in rows)
        p95 = times[int(0.95 * (total - 1))]
        per_prompt[path.stem + "@" + task] = {f"{k[0]}@{k[1]}": v for k, v in passes.items()}
        lines.append(
            f"| {task} | {path.stem.replace('__', ' ')} | {right}/{total} | {right / total:.0%} "
            f"| {extra} | {statistics.median(times):.0f} | {p95} | {rows[0]['weights_gb']} |"
        )
    print(
        "| Task | Cell | Right | Share | As pasted today | All phrasings | Ungraded "
        "| Median ms | p95 ms | Weights GB |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    print("\n".join(lines))
    (HERE / "results" / "scores.json").write_text(json.dumps(per_prompt, indent=1))
    UNGRADED.parent.mkdir(exist_ok=True)
    UNGRADED.write_text(json.dumps({k: sorted(v) for k, v in ungraded.items()}, indent=1))
    print(f"\n{sum(len(v) for v in ungraded.values())} terminal commands have no grade yet.")


if __name__ == "__main__":
    main()
