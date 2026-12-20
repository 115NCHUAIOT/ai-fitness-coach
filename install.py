"""Install the core applications' existing local requirements."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
REQUIREMENTS = ("requirements.txt", "requirements-food.txt", "requirements-nutrition.txt")


def copy_config(root: Path) -> None:
    source = root / "config" / "config.yaml.example"
    destination = root / "config" / "config.yaml"
    try:
        with destination.open("x", encoding="utf-8") as target:
            target.write(source.read_text(encoding="utf-8"))
        if os.name != "nt":
            destination.chmod(0o600)
    except FileExistsError:
        pass


def node_version_error(version: str) -> str | None:
    match = re.match(r"v?(\d+)\.", version.strip())
    if match and int(match.group(1)) >= 20:
        return None
    return f"Node.js >=20 is required for the assistant WebUI; found {version or 'unknown'}. Use the WebUI .nvmrc."


def check_node_version() -> str | None:
    if not shutil.which("npm"):
        return None
    node = shutil.which("node")
    if not node:
        return "npm is present but Node.js was not found on PATH."
    result = subprocess.run([node, "--version"], capture_output=True, text=True)
    if result.returncode:
        return "Unable to determine the Node.js version required for the assistant WebUI."
    return node_version_error(result.stdout.strip())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check Python, Node.js, and requirements without installing")
    args = parser.parse_args()
    missing = [name for name in REQUIREMENTS if not (ROOT / "config" / name).is_file()]
    if sys.version_info < (3, 11) or missing:
        print(f"Python 3.11+ required; missing requirements: {', '.join(missing) or 'none'}", file=sys.stderr)
        return 1
    node_error = check_node_version()
    if node_error:
        print(node_error, file=sys.stderr)
        return 1
    if args.check:
        print("Core requirements are present; Python and Node.js versions are supported.")
        return 0
    copy_config(ROOT)
    env = ROOT / "app" / ".venv"
    if not env.exists():
        venv.create(env, with_pip=True)
    python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    pip_env = os.environ.copy()
    pip_env.pop("PYTHONPATH", None)
    pip_env.pop("PYTHONHOME", None)
    pip_env["PYTHONNOUSERSITE"] = "1"
    for name in REQUIREMENTS:
        subprocess.run(
            [str(python), "-m", "pip", "install", "-r", str(ROOT / "config" / name)],
            check=True,
            env=pip_env,
        )
    webui = ROOT / "app" / "integrations" / "cybor_assistant" / "proj" / "webUI"
    if shutil.which("npm"):
        subprocess.run(["npm", "ci", "--ignore-scripts"], cwd=webui, check=True)
    else:
        print("npm not found; assistant WebUI dependencies were not installed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
