"""``gauge-contract DIRECTORY`` or ``gauge-contract KIND FILE``."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from gauge_contract import KINDS, check, check_directory

USAGE = f"""usage: gauge-contract DIRECTORY    an export, laid out like the read API
       gauge-contract KIND FILE     KIND is {", ".join(KINDS)}"""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 1 and Path(args[0]).is_dir():
        problems = check_directory(Path(args[0]))
    elif len(args) == 2 and args[0] in KINDS:
        try:
            document = json.loads(Path(args[1]).read_text())
        except (OSError, ValueError) as error:
            print(f"cannot read {args[1]}: {error}", file=sys.stderr)
            return 2
        problems = check(args[0], document)
    else:
        print(USAGE, file=sys.stderr)
        return 2
    for problem in problems:
        print(problem)
    print("breaks the contract" if problems else "keeps the contract")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
