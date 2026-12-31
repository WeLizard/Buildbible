"""Is the owner's Studio busy? Jobs of every connected project that the journal shows queued or running and whose
worker is alive. Used by tools/restart_studio.ps1 before a restart (a restart stops running jobs).

    python -B tools/studio_busy.py             exit 0: nothing runs; exit 1: prints the running jobs
    python -B tools/studio_busy.py --services  the processes of the programs opened from the Studio: they are its
                                               children, but they go on without it and it finds them again

The state folder is found as the Studio finds it (BUILDBIBLE_STATE_DIR, BUILDBIBLE_HOME, the per-user folder or its
state_dir.txt). Read only.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from buildbible.onboarding import services  # noqa: E402
from buildbible.onboarding.machine_tools import running_jobs  # noqa: E402
from buildbible.storage.db import get_default_db_path  # noqa: E402


if __name__ == "__main__":
    if sys.argv[1:] == ["--services"]:
        print(*services.started_pids(get_default_db_path().parent), sep="\n")
        sys.exit(0)
    rows = running_jobs(get_default_db_path())
    for row in rows:
        print(row)
    sys.exit(1 if rows else 0)
