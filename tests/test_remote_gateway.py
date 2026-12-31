"""The owner's HTTPS gateway: which Studio operations may reach the PC from outside."""
from __future__ import annotations

import pytest

from buildbible.server.public_policy import owner_route, pc_owner_route

P = "/api/connected/pilot"

# Owner's decision 2026-12-03: agent duty, agent runs and program start/stop work from outside.
PC_ONLY = [
    ("GET", "/api/duty"), ("PUT", "/api/duty"),
    ("GET", f"{P}/duty"), ("PUT", f"{P}/duty/settings"), ("PUT", f"{P}/duty/instructions"),
    ("POST", f"{P}/duty/events"), ("DELETE", f"{P}/duty/events/e-1"),
    ("POST", f"{P}/duty/timers"), ("DELETE", f"{P}/duty/timers/t-1"),
    ("GET", f"{P}/duty/notes/plan.md"), ("DELETE", f"{P}/duty/notes/plan.md"),
    ("POST", f"{P}/duty/reports/r-1/read"), ("POST", f"{P}/duty/tick"),
    ("GET", f"{P}/runs"), ("POST", f"{P}/runs"), ("GET", f"{P}/runs/run-1"),
    ("POST", f"{P}/runs/run-1/cancel"), ("POST", f"{P}/runs/run-1/continue"),
    ("POST", f"{P}/route/verify-said"),
    # V-111: which files an agent read and changed, read-only
    ("GET", f"{P}/runs/run-1/files"), ("GET", f"{P}/runs/run-1/files/diff"), ("POST", f"{P}/runs/run-1/seen"), ("POST", f"{P}/runs/run-1/quiet"),
    ("POST", f"{P}/runs/run-1/handoff"), ("POST", f"{P}/runs/run-1/handoff/later"),
    ("POST", "/api/services/blender/start"), ("POST", "/api/services/blender/stop"),
    ("GET", "/api/services/blender/log"),
    ("GET", "/api/machine/status"), ("GET", "/api/machine/attention"),
    # V-85: pipelines run on the PC; the owner's verdict reaches it through the gateway as well
    ("GET", f"{P}/pipelines"), ("POST", f"{P}/pipelines/text-video-motion/runs"),
    ("GET", f"{P}/pipeline-runs/p-0123456789abcdef0123"),
    ("POST", f"{P}/pipeline-runs/p-0123456789abcdef0123/takes/video/2/verdict"),
    ("POST", f"{P}/pipeline-runs/p-0123456789abcdef0123/takes/video/2/review"),
    ("POST", f"{P}/pipeline-runs/p-0123456789abcdef0123/steps/motion/again"),
    ("POST", f"{P}/pipeline-runs/p-0123456789abcdef0123/stop"),
    # New remote screens: production workspace, capability library, runtime settings, tool status.
    ("GET", f"{P}/workspace"), ("GET", f"{P}/workspace/areas/modeling"), ("GET", f"{P}/workspace/search"),
    ("GET", f"{P}/workspace/resources/res:0123456789ab"), ("GET", f"{P}/workspace/resources/asset:hero.glb"),
    ("POST", f"{P}/workspace/capture"),
    ("GET", f"{P}/capabilities"), ("GET", f"{P}/capabilities/contact-sheet.v1"),
    ("GET", f"{P}/capabilities/contact-sheet.v1/workbench"), ("PUT", f"{P}/capabilities/contact-sheet.v1"),
    ("POST", "/api/capabilities/import"),
    ("GET", "/api/workbench/runtimes"), ("GET", "/api/workbench/runtimes/comfyui"),
    ("PUT", "/api/workbench/runtimes/comfyui"),
    ("GET", "/api/workbench/tools/motion-studio/status"), ("GET", "/api/workbench/tools/review-board/status"),
    # V-111: browser notifications are kept and sent on the PC
    ("GET", "/api/push"), ("POST", "/api/push/devices"), ("DELETE", "/api/push/devices/d-0123456789ab"),
    ("POST", "/api/push/devices/d-0123456789ab/test"),
]
STILL_LOCAL = [
    ("POST", "/api/machine/stop-all"), ("POST", "/api/machine/checks"),
    ("POST", "/api/services/from-catalog"), ("POST", "/api/services/blender/bind"),
    ("POST", "/api/services/blender/free"), ("POST", "/api/services/Bad/start"),
    ("GET", "/api/mobile-device/status"), ("POST", f"{P}/disconnect"), ("POST", f"{P}/relink"),
    ("DELETE", f"{P}/duty"), ("PUT", f"{P}/duty/events"), ("POST", f"{P}/runs/run-1/delete"),
    ("GET", f"{P}/duty/notes/a/b"),
    ("GET", f"{P}/pipeline-runs/../../x"), ("POST", f"{P}/pipeline-runs/p-1/stop"),
    # registering a folder as a plugin runs its code in the Studio: only at the PC itself
    ("POST", "/api/workbench/plugins"),
    ("GET", f"{P}/workspace/../x"), ("GET", f"{P}/workspace/areas/../x"),
    ("GET", f"{P}/workspace/resources/res:xyz"), ("POST", f"{P}/workspace/other"),
    ("GET", f"{P}/capabilities/../x"), ("PUT", f"{P}/capabilities/../x"),
    ("GET", "/api/workbench/runtimes/../x"), ("PUT", "/api/workbench/runtimes/../x"),
    ("GET", "/api/workbench/tools/../status"),
    ("DELETE", "/api/push/devices"), ("DELETE", "/api/push/devices/../x"), ("POST", "/api/push/devices/d-1/test"),
    ("PUT", "/api/push/devices"), ("GET", "/api/push/devices/d-0123456789ab/test"),
]


@pytest.mark.parametrize("method,path", PC_ONLY)
def test_pc_operations_go_only_through_the_pc_bridge(method, path):
    assert pc_owner_route(method, path)
    assert not owner_route(method, path)  # the server's own copy never runs them


@pytest.mark.parametrize("method,path", STILL_LOCAL)
def test_other_operations_stay_in_the_local_studio(method, path):
    assert not pc_owner_route(method, path)


# The owner answers questions from outside: the two answer routes only, nothing around them.
ANSWERS = [
    ("POST", f"{P}/registers/answer"),
    ("POST", f"{P}/agent-questions/e-0123456789abcdef0123456789abcdef/answer"),
    ("POST", "/api/projects/pilot/questions/Q-1/answer"),
]
NOT_ANSWERS = [
    ("POST", f"{P}/agent-questions/e-1/continue"),
    ("POST", f"{P}/agent-questions/e-1/answer/extra"),
    ("POST", f"{P}/agent-questions/../answer"),
    ("POST", f"{P}/agent-questions/a..b/answer"),
    ("POST", f"{P}/agent-questions/e-1/apply"),
    ("PUT", f"{P}/agent-questions/e-1/answer"),
    ("POST", "/api/projects/pilot/questions"),
    ("POST", "/api/projects/pilot/questions/Q-1/apply"),
    ("POST", "/api/projects/pilot/questions/../answer"),
    ("POST", "/api/projects/pilot/questions/Q-1/answer/extra"),
    ("PUT", "/api/projects/pilot/questions/Q-1/answer"),
]


@pytest.mark.parametrize("method,path", ANSWERS)
def test_owner_answers_are_open_from_outside(method, path):
    assert owner_route(method, path) and pc_owner_route(method, path)


@pytest.mark.parametrize("method,path", NOT_ANSWERS)
def test_answering_opens_nothing_else(method, path):
    assert not owner_route(method, path) and not pc_owner_route(method, path)


# A review comment/rating is saved on the project's PC through its bridge.
def test_workbench_tool_action_is_open_only_through_the_pc_bridge():
    path = "/api/workbench/tools/review-board/action"
    assert pc_owner_route("POST", path)
    for bad in ("/api/workbench/tools/../action", "/api/workbench/tools/review-board/action/x",
                "/api/workbench/tools/review-board/action/", "/api/workbench/tools/review-board/status",
                "/api/workbench/tools/review-board/other"):
        assert not pc_owner_route("POST", bad), bad
    assert not pc_owner_route("GET", path)

