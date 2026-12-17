"""python -m luxeia_site validate <building folder>"""

import sys

from .model import SiteError, load_folder


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "validate":
        print("Usage: python -m luxeia_site validate <building folder>")
        return 2
    try:
        b = load_folder(argv[1])
    except SiteError as e:
        print(f"{len(e.problems)} problem(s):")
        for p in e.problems:
            print(f"  - {p}")
        return 1
    devices = sum(len(f.devices) for f in b.flats)
    n = lambda count, word: f"{count} {word}{'' if count == 1 else 's'}"  # noqa: E731
    print(f"OK: {b.name} ({b.key}): {n(len(b.floors), 'floor')}, {n(len(b.flats), 'flat')}, {n(devices, 'device')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
