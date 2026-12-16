"""Bridge from Python to our read-only TypeScript analyzer (no Python dependencies)."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def analyze(directory: Path) -> dict:
    directory = directory.resolve()
    if not directory.is_dir():
        raise ValueError(f"Not a directory: {directory}")
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Install Node.js 22 or newer first.")
    result = subprocess.run(
        [node, str(ROOT / "analyzer" / "index.mjs"), str(directory)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "Analyzer failed without an error message.")
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Unsupported analyzer response.")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=ROOT / "fixtures" / "tiny-app")
    args = parser.parse_args()
    try:
        print(json.dumps(analyze(args.directory), indent=2))
        return 0
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
