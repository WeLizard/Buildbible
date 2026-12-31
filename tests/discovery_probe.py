"""Count imports, configure calls and child launches in a fresh CLI process (tests only)."""
import functools
import importlib.machinery
import json
import runpy
import sys
from pathlib import Path

log = Path(sys.argv.pop(1))
entry = Path(__file__).resolve().parents[1] / "tools" / "buildbible_entry.py"


def record(kind, name):
    with log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps([kind, name]) + "\n")


class ExtensionObserver:
    def find_spec(self, fullname, path, target=None):
        if not fullname.startswith("buildbible.extensions."):
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec is None or not hasattr(spec.loader, "exec_module"):
            return spec
        original = spec.loader.exec_module

        def observe(module):
            original(module)
            record("import", fullname)
            configure = getattr(module, "configure", None)
            if callable(configure):
                @functools.wraps(configure)
                def counted(*args, **kwargs):
                    record("configure", fullname)
                    return configure(*args, **kwargs)
                module.configure = counted

        spec.loader.exec_module = observe
        return spec


def audit(event, args):
    if event == "subprocess.Popen":
        name = "locale_adapter.py" if "locale_adapter.py" in str(args[1]) else Path(str(args[0])).name
        record("launch", name)


sys.meta_path.insert(0, ExtensionObserver())
sys.addaudithook(audit)
sys.argv[0] = str(entry)
runpy.run_path(str(entry), run_name="__main__")
