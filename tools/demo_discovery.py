"""Run the local discovery demonstration in a new directory inside this checkout."""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regression", action="store_true", help="Also check existing Jobs, MCP and setup paths")
    parser.add_argument("--studio", action="store_true", help="Run both isolated browser checks instead of pytest")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    parent = root / ".pilot-runs"
    parent.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="demo-", dir=parent))
    env = dict(os.environ, TEMP=str(run), TMP=str(run), TMPDIR=str(run), USERPROFILE=str(run),
               HOME=str(run), BUILDBIBLE_STATE_DIR=str(run / "state"),
               PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONUNBUFFERED="1")
    env.pop("BUILDBIBLE_MCP_PROFILE", None)
    if args.studio:
        env.update(BB_E2E_OUT=str(run), PYTHONPATH=str(root / "src"))
        print(f"Studio artifacts: {run}", flush=True)
        passed = True
        for script in ("studio_manual_work_check", "studio_security_check"):
            log = run / (script + ".log")
            with log.open("wb") as stream:
                code = subprocess.run([sys.executable, "-B", str(root / "tools/e2e" / (script + ".py"))],
                                      cwd=root, env=env, stdout=stream, stderr=subprocess.STDOUT).returncode
            print(f"{script}: exit {code}, {log}", flush=True)
            if code:
                print(log.read_text(encoding="utf-8", errors="replace")[-2600:])
            passed = passed and code == 0
        return 0 if passed else 1
    suites = ["tests/test_discovery_pilot.py", "tests/test_capability_library.py"]
    if args.regression:
        suites.extend(["tests/test_workbench_jobs.py", "tests/test_workbench_jobs_background.py",
                       "tests/test_mcp_server.py", "tests/test_u12_jobs_mcp_services.py",
                       "tests/test_agent_setup.py", "tests/test_project_tools.py", "tests/test_mobile_device.py",
                       "tests/test_core_has_no_product_knowledge.py"])
    print(f"Demo artifacts: {run}", flush=True)
    command = [sys.executable, "-B", "-m", "pytest", "-q", "--tb=short", "-rXxs", "-p", "no:cacheprovider",
               "-s", "--basetemp", str(run / "pytest"), *suites]
    log = run / "pytest.log"
    print(f"Test log: {log}", flush=True)
    with log.open("wb") as output:
        code = subprocess.run(command, cwd=root, env=env, stdout=output, stderr=subprocess.STDOUT).returncode
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines:
        if "DISCOVERY_" in line:
            print(line)
    print("\n".join(lines[-20:]))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
