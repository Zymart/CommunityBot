"""Shared launcher for main.py and hosts configured to start app.py."""

import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import sys
import sysconfig

ROOT = Path(__file__).resolve().parent
BOT = ROOT / "CommunityBot.py"
REQUIREMENTS = ROOT / "requirements.txt"


def ready(folder, env):
    # Probe in a separate interpreter so a failed import cannot leave stale modules.
    result = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, sys.argv[1]); "
         "from discord import app_commands; from dotenv import dotenv_values",
         str(folder)],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )
    if result.returncode:
        print("Dependency check:", result.stderr.strip().splitlines()[-1:] or result.returncode, flush=True)
        return False
    return True


def main():
    if not BOT.is_file():
        raise SystemExit("Keep your bot code in CommunityBot.py beside this app.py launcher.")
    if not REQUIREMENTS.is_file():
        raise SystemExit("Upload the project's requirements.txt next to app.py.")
    tag = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()[:12]
    cache = ROOT / ".communitybot-deps" / f"{sys.implementation.cache_tag}-{sysconfig.get_platform()}-{tag}"
    env = os.environ.copy()
    env.pop("DISCORD_TOKEN", None)
    env.pop("BOT_TOKEN", None)
    env.pop("GIT_TOKEN", None)
    env.pop("DISCORD_GUILD_ID", None)
    if not ready(cache, env):
        print("Installing CommunityBot dependencies in the bot folder...", flush=True)
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
             "--no-input", "--no-user", "--no-cache-dir", "--only-binary=:all:",
             "--upgrade", "--target", str(cache), "-r", str(REQUIREMENTS)],
            cwd=ROOT, env=env,
        )
        if result.returncode:
            raise SystemExit("Install failed. Check the first pip ERROR line above.")
        if not ready(cache, env):
            raise SystemExit("Python still cannot load the packages. See the dependency check above.")
    print("Dependencies ready. Starting CommunityBot.", flush=True)
    sys.path[:0] = [str(cache), str(ROOT)]
    runpy.run_path(str(BOT), run_name="__main__")


if __name__ == "__main__":
    main()
