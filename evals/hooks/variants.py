"""The prompt each eval cell sends: the shipped hook prompts and the variants tried against them."""

import runpy
from pathlib import Path

from kiku_sidecar.chat_model import Examples

ROOT = Path(__file__).parents[2]
TERMINAL = runpy.run_path(str(ROOT / "examples" / "terminal.py"))
MAC_COMMANDS = runpy.run_path(str(ROOT / "examples" / "mac_commands.py"))
WEB_SEARCH = runpy.run_path(str(ROOT / "examples" / "web_search.py"))

FENCE_ALLOWED = (
    "Write the zsh command for macOS that does what the user asks, run from the folder they mean. "
    "Reply with the command alone."
)
ROLE = "You are an expert macOS command-line user. "
# The shipped prompt with its format rule stated without the words "code fence".
PLAIN_TEXT = (
    "Write the zsh command for macOS that does what the user asks, run from the folder they mean. "
    "Reply in plain text with the command alone, on one line."
)
# None of these asks for what a suite request asks for.
MACOS_EXAMPLES: Examples = (
    ("show the five biggest folders in my home folder.", "du -sh ~/*/ | sort -rh | head -5"),
    ("show every process owned by root sorted by CPU.", "ps -U root -r -o pid,pcpu,comm"),
    ("replace tabs with four spaces in notes.txt.", "sed -i '' $'s/\\t/    /g' notes.txt"),
    ("copy the current folder path to the clipboard.", "pwd | pbcopy"),
    ("lowercase the name of every file in this folder.", 'for f in *; do mv "$f" "${f:l}"; done'),
    ("show when each file in this folder was last modified.", "stat -f '%Sm %N' *"),
    ("open my downloads folder.", "open ~/Downloads"),
    ("show my public IP address.", "curl -s https://ifconfig.me"),
    ("turn every PNG in this folder into a JPEG.", "sips -s format jpeg *.png --out ."),
    ("show the last commit message.", "git log -1 --pretty=%B"),
)

type Variant = tuple[str, Examples]

# Each task's variants by name, as (system prompt, few-shot examples).
VARIANTS: dict[str, dict[str, Variant]] = {
    "terminal": {
        "P0": (TERMINAL["PROMPT"], ()),
        "PF": (FENCE_ALLOWED, ()),
        "P2": (ROLE + TERMINAL["PROMPT"], MACOS_EXAMPLES),
        "P2F": (ROLE + FENCE_ALLOWED, MACOS_EXAMPLES),
        "R0": (ROLE + TERMINAL["PROMPT"], ()),
        "W1": (PLAIN_TEXT, ()),
        "E1": (TERMINAL["PROMPT"], MACOS_EXAMPLES[:1]),
        "E3": (TERMINAL["PROMPT"], MACOS_EXAMPLES[:3]),
        "E5": (TERMINAL["PROMPT"], MACOS_EXAMPLES[:5]),
        "E10": (TERMINAL["PROMPT"], MACOS_EXAMPLES),
    },
    "mac_commands": {"H0": (MAC_COMMANDS["PARSE"], MAC_COMMANDS["EXAMPLES"])},
    "web_search": {"H0": (WEB_SEARCH["PARSE"], WEB_SEARCH["EXAMPLES"])},
}
