"""Paths exposed by the authenticated public Studio gateways."""
from __future__ import annotations

import re

CONNECTED = r"/api/connected/[^/]+"
PROJECT = r"/api/projects/[^/]+"
READ_METHODS = frozenset({"GET", "HEAD"})
_READ_GLOBAL = frozenset({
    "/api/session", "/api/health", "/api/connected", "/api/attention", "/api/questions", "/api/catalog", "/api/projects",
    "/api/kits", "/api/tools", "/api/stubs", "/api/stubs/in-work", "/api/programs/catalog", "/api/services",
    "/api/workbench/tools",
})
_WORKBENCH_UI_READ = re.compile(r"/api/workbench/ui/[a-z0-9][a-z0-9._-]*(?:/.*)?")
_CONNECTED_READ = re.compile(
    rf"{CONNECTED}(?:/(?:timeline|registers|route|workbench|files|file|find|inspect|icon"
    r"|actions|checks|tools|conveyor(?:/(?:sources|cards?|packages|things/t-[0-9a-f]{8}/packages))?|world(?:/[^/]+)?))?"
)
_PROJECT_READ = re.compile(
    rf"{PROJECT}(?:/(?:tasks|graph|objects(?:/[^/]+)?|questions|decisions))?"
)
_SERVICE_READ = re.compile(r"/api/services/[^/]+/(?:status|embed)")
_QUESTION_ID = r"(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}"
_CAPABILITY = r"(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._-]{0,119}"
_WORKSPACE_AREA = r"[a-z][a-z0-9_]{0,63}"
_RESOURCE_ID = r"(?:res:[0-9a-f]{12}|asset:(?!\.)[\w.-]{1,80})"
_THING = r"t-[0-9a-f]{8}"
_STEP = r"[a-z][a-z0-9_]{0,63}"
_RUNTIME = r"[a-z0-9][a-z0-9._-]{0,63}"
_TOOL_ID = r"[a-z0-9][a-z0-9_-]{0,63}"
_MAP = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}"
_WRITE = {
    "POST": re.compile(
        rf"{CONNECTED}/(?:events|manual-work|registers/answer|questions/(?:decide|take-back)|route/place|agent-questions/{_QUESTION_ID}/answer)"
        rf"|{PROJECT}/(?:tasks|questions/{_QUESTION_ID}/answer)"
        # The conveyor (V-91) writes the project's journal like the events above.
        rf"|{CONNECTED}/conveyor/(?:releases|sync|card(?:/(?:take|look|fields))?|things(?:/{_THING}/(?:recheck|steps/{_STEP}))?)"
    ),
    "PUT": re.compile(rf"{PROJECT}/tasks/[^/]+(?:/status)?"),
    "PATCH": re.compile(rf"{PROJECT}/tasks/[^/]+/status|{CONNECTED}/conveyor/things/{_THING}"),
    "DELETE": re.compile(rf"{CONNECTED}/conveyor/(?:things/{_THING}|card/fields/{_STEP})"),
}

# The Windows peer can check the real project roots before a file operation.
# Keep those routes out of the standalone server's owner policy.
# Agent duty, agent runs and program start/stop act on the PC, so they also stay PC-only
# (owner's decision 2026-12-03: these work from outside through the authenticated gateway).
_ID = r"[^/]+"
_SERVICE = r"/api/services/[a-z0-9][a-z0-9_-]{0,63}"
_SLUG = r"[a-z0-9][a-z0-9-]{0,63}"
_RUN = r"p-[0-9a-f]{20}"
_SKILL = r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}"
_PC_READ = re.compile(
    r"/api/editor/[a-z0-9_-]+/(?:recipe|schema|source|artifact/[0-9a-f]{32}|results/[a-zA-Z0-9_.-]+/[0-9a-f]{32}/[a-z]+[.](?:png|json|glb))|"
    rf"{PROJECT}/(?:documents|files/content)"
    rf"|{CONNECTED}/(?:actions/runs/run-[0-9a-f]{{12}}|jobs(?:/j-[0-9a-f]{{24}})?)"
    rf"|/api/duty|{CONNECTED}/duty(?:/notes/{_ID})?"
    rf"|{CONNECTED}/runs(?:/{_ID}(?:/files(?:/diff)?)?)?"
    rf"|{CONNECTED}/pipelines|{CONNECTED}/pipeline-runs/{_RUN}"
    rf"|{CONNECTED}/workspace(?:/areas/{_WORKSPACE_AREA}|/search|/resources/{_RESOURCE_ID})?"
    rf"|{CONNECTED}/documents(?:/(?:page|block|search|history|version))?|{CONNECTED}/lists/tasks|{CONNECTED}/(?:now|front)"
    rf"|{CONNECTED}/capabilities(?:/{_CAPABILITY}(?:/workbench)?)?|{CONNECTED}/tools/{_TOOL_ID}/guide"
    rf"|/api/workbench/runtimes(?:/{_RUNTIME})?|/api/workbench/tools/{_TOOL_ID}/status|/api/push"
    rf"|{_SERVICE}/log|/api/machine/(?:status|attention|tools|skills(?:/{_SKILL})?)|/api/snip/projects"
)
_PC_WRITE = {
    "POST": re.compile(
        rf"{CONNECTED}/(?:actions/act-[0-9a-f]{{8}}/run|actions/runs/run-[0-9a-f]{{12}}/cancel"
        r"|jobs(?:/j-[0-9a-f]{24}/(?:cancel|hurry|keep))?|assets(?:/upload|/[^/]+/(?:apply|undo))?)"
        r"|/api/workbench/reload"
        r"|/api/editor/[a-z0-9_-]+/(?:upload|render|save|build|uv|flatten|relief|picture|upscale|material-compose|material-rebuild|export-glb)"
        rf"|{CONNECTED}/duty/(?:events|timers|tick|reports/{_ID}/read)"
        rf"|{CONNECTED}/runs(?:/{_ID}/(?:cancel|continue|seen|quiet|handoff(?:/later)?))?|{CONNECTED}/route/verify-said"
        rf"|{CONNECTED}/pipelines/{_SLUG}/runs|{CONNECTED}/gated-runs|{CONNECTED}/pipeline-runs/{_RUN}"
        rf"/(?:stop|takes/{_SLUG}/[0-9]{{1,3}}/(?:review|verdict)|steps/{_SLUG}/(?:again|compare))"
        rf"|{CONNECTED}/documents/new|{CONNECTED}/tasks/decide|{CONNECTED}/lists/(?:tasks/status|records(?:/remove)?|ideas/state)"
        r"|/api/workbench/tools/[a-z0-9][a-z0-9_-]{0,63}/action"
        rf"|{CONNECTED}/conveyor/(?:packages/plan|things/{_THING}/packages)"  # copies files: only where they are
        rf"|{CONNECTED}/workspace/capture|/api/capabilities/import"
        rf"|{CONNECTED}/world/{_MAP}/rebuild"  # a map is drawn anew from what lies in the companion
        rf"|{CONNECTED}/snapshots"  # a picture taken in the page (V-190); the helper of the PC stays on the PC
        rf"|{_SERVICE}/(?:start|stop)|/api/machine/tools/rebuild|/api/machine/(?:failures/(?:again|away)|agents/renew|translate)|/api/machine/skills/{_SKILL}/(?:main|unify|restore)|/api/push/devices(?:/d-[0-9a-f]{{12}}/test)?"
    ),
    "PUT": re.compile(
        rf"{PROJECT}/files/content|{CONNECTED}/assets/[^/]+/content"
        rf"|/api/duty|{CONNECTED}/duty/(?:settings|instructions)"
        rf"|{CONNECTED}/documents/(?:page|block)|{CONNECTED}/lists/records"
        rf"|{CONNECTED}/capabilities/{_CAPABILITY}|/api/workbench/runtimes/{_RUNTIME}"
        rf"|{CONNECTED}/tools/{_TOOL_ID}/guide|{CONNECTED}/world/{_MAP}/edits"
    ),
    "DELETE": re.compile(rf"{CONNECTED}/duty/(?:events|timers|notes)/{_ID}|/api/push/devices/d-[0-9a-f]{{12}}"),
}


def owner_route(method: str, path: str) -> bool:
    if method in READ_METHODS:
        return bool(path == "/" or path.startswith("/static/") or path in _READ_GLOBAL
                    or _WORKBENCH_UI_READ.fullmatch(path)
                    or _CONNECTED_READ.fullmatch(path) or _PROJECT_READ.fullmatch(path)
                    or _SERVICE_READ.fullmatch(path))
    policy = _WRITE.get(method)
    return policy is not None and policy.fullmatch(path) is not None


def pc_owner_route(method: str, path: str) -> bool:
    if owner_route(method, path):
        return True
    policy = _PC_READ if method in READ_METHODS else _PC_WRITE.get(method)
    return policy is not None and policy.fullmatch(path) is not None
