"""Start with "terminal", "command line", "shell" or "bash" and the command is pasted, never run."""

import re
from typing import override

from kiku import Plugin, load_model

MODEL = "mlx-community/Qwen2.5-Coder-7B-Instruct-4bit"
WORDS = "terminal|command[- ]?line|shell|bash"
PREFIX = re.compile(rf"\W*(?:{WORDS})\b\W*(.+)", re.IGNORECASE | re.DOTALL)
PROMPT = (
    "Write the zsh command for macOS that does what the user asks, run from the folder they mean. "
    "Output only the command, on one line, with no code fence and no explanation."
)
EXAMPLES = (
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


class Terminal(Plugin):
    def __init__(self) -> None:
        self.model = load_model(MODEL)

    @override
    def on_cleaned(self, t: str) -> str:
        """Return the command that does what was asked, in place of the request."""
        said = PREFIX.match(t)
        if not said:
            return t
        reply = self.model.prompt(PROMPT, said[1], EXAMPLES)
        return reply.strip("` \n") or t
