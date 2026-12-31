"""«Перечитать» picks up changed code of the packages the workbench modules lean on, not of the modules alone."""
import sys

from buildbible import extensions
from buildbible.extensions.motion_studio import engine_exec
from buildbible.onboarding import jobs


def test_reload_takes_the_helpers_of_a_workbench_module_anew(tmp_path):
    jobs.load_operations(tmp_path)
    motion = sys.modules["buildbible.extensions.workbench.motion"]
    helper = motion.engine_exec
    helper.OLD_CODE = True  # what the running Studio holds
    jobs.load_operations(tmp_path, reload_modules=True)
    fresh = sys.modules["buildbible.extensions.workbench.motion"]
    assert fresh.engine_exec is not helper and not hasattr(fresh.engine_exec, "OLD_CODE")
    assert fresh.engine_exec is sys.modules["buildbible.extensions.motion_studio.engine_exec"]
    assert extensions.motion_studio.engine_exec is fresh.engine_exec
    assert not jobs.LOAD_ERRORS
    assert "motion-generate-clip" in jobs.OPERATIONS and "video-to-motion" in jobs.OPERATIONS


def test_the_next_test_works_with_the_modules_it_imported(tmp_path):
    """Runs right after the reload above: the file-level imports of every test must still be the living modules."""
    jobs.load_operations(tmp_path)
    motion = sys.modules["buildbible.extensions.workbench.motion"]
    assert engine_exec is sys.modules["buildbible.extensions.motion_studio.engine_exec"]
    assert motion.engine_exec is engine_exec and extensions.motion_studio.engine_exec is engine_exec
