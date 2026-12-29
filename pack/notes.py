"""Generate GitHub release Markdown with images anchored to a public tag. No network calls."""

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def render(repository, tag):
    if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", repository):
        raise ValueError("Expected owner/repository")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.-]+)?", tag):
        raise ValueError("Expected a release tag, e.g. v1.6.0")
    body = (ROOT / "RELEASE.md").read_text(encoding="utf-8")
    images = re.findall(r"\((docs/screenshots/[a-z-]+\.png)\)", body)
    if not images or any(not (ROOT / image).is_file() for image in images):
        raise ValueError("Missing screenshots")
    return body.replace(
        "(docs/screenshots/", f"(https://raw.githubusercontent.com/{repository}/{tag}/docs/screenshots/"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument("--tag", default="v1.6.0")
    args = parser.parse_args()
    result = render(args.repository, args.tag)
    dest = ROOT / "dist" / "release.md"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(result, encoding="utf-8")
    print(dest)
