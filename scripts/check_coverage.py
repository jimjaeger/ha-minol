"""Check that every module is covered by more than 95 %, as the quality scale requires.

The portal tests and the Home Assistant tests run separately, so combine their data first:

COVERAGE_FILE=.coverage.portal uv run pytest --cov
COVERAGE_FILE=.coverage.home-assistant uv run --group ha pytest --cov     (Linux/WSL)
uv run coverage combine --keep .coverage.portal .coverage.home-assistant
uv run coverage json -o coverage.json
uv run scripts/check_coverage.py coverage.json
"""

import json
import sys

MINIMUM = 95.0


def main(path: str) -> int:
    with open(path, encoding="utf-8") as file:
        files = json.load(file)["files"]
    failed = False
    for name, data in sorted(files.items()):
        percent = data["summary"]["percent_covered"]
        too_low = percent <= MINIMUM
        failed |= too_low
        print(f"{'FAIL' if too_low else 'ok  '} {percent:6.1f} %  {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
