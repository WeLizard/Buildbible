"""One MCP connection for registered companion projects in the local BuildBible profile.

The server accepts project ids from the profile registry, never filesystem paths supplied by
the MCP client. Workbench execution reuses ``jobs`` and its persisted job contract. Workers run
in this MCP process for the pilot; the process must stay alive while a job is running.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ..storage.db import DatabaseManager, get_default_db_path
from ..storage.project_store import ProjectStore
from ..storage.safe_io import safe_resolve_path
from . import changes as ch
from . import jobs, machine_tools, services, tool_guides
from .copies import with_news
from .mcp_server import _explained, _server_class

# Tools a memo may name that only the server of a project has: here they are told apart, not looked for in vain.
PROJECT_SERVER_ONLY = ("add_thing", "conveyor_sources", "conveyor_step", "fill_card", "list_operations", "review_help", "save_package", "workspace_browse",
                       "workspace_resource", "workspace_search", "world_edits", "world_map", "world_maps", "world_save_edits")
_WORD = re.compile(r"[\w]+", re.UNICODE)
_MAX_RESULT_BYTES = 64 * 1024
_TEXT_SUFFIXES = {".json", ".txt", ".md", ".csv", ".log"}
_SECRET_FIELD = re.compile(r"secret|token|password|credential|api.?key|private", re.IGNORECASE)
_RUNTIME_PATH_FIELDS = {"executable", "python", "binary", "model_dir", "cache_dir"}
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
_SAFE_VERSION_FIELDS = {"version", "runtime_version"}


def _norm(value: str) -> str:
    return unicodedata.normalize("NFKC", str(value)).casefold().strip()


def _tokens(value: str) -> List[str]:
    return list(dict.fromkeys(token for token in _WORD.findall(_norm(value)) if len(token) > 1))


def _word_matches(left: str, right: str) -> bool:
    if left == right:
        return True
    return len(left) >= 4 and len(right) >= 4 and left[:4] == right[:4]


def _matched_query_terms(query: str, content: str) -> int:
    needles, words = _tokens(query), _tokens(content)
    return sum(any(_word_matches(needle, word) for word in words) for needle in needles)


def _operation_tags(operation: jobs.Operation, description: str) -> List[str]:
    """Use explicit extension tags when present, plus stable searchable words from its contract."""
    explicit = getattr(operation, "tags", ()) or ()
    values = [str(tag) for tag in explicit if isinstance(tag, str)]
    values.extend(_tokens(" ".join((operation.id, operation.title, description,
                                    *operation.inputs, *operation.outputs,
                                    *operation.labels.values()))))
    return list(dict.fromkeys(_norm(tag) for tag in values if _norm(tag)))


class ProfileWorkbench:
    """Resolve project ids from one profile DB and expose only the selected companion projects."""

    def __init__(self, agent: str, project_ids: Optional[Sequence[str]] = None):
        ch._check_name("agent", agent)
        self.agent = agent
        self.by = f"agent:{agent}"
        self.db_path = get_default_db_path()
        if not self.db_path.is_file():
            raise ValueError(f"Локальный профиль BuildBible не найден: {self.db_path}")
        self.state_dir = self.db_path.parent
        # The DB is already required to exist above; DatabaseManager follows the same local profile
        # migrations as the Studio, instead of opening a second project registry.
        self.projects = ProjectStore(DatabaseManager(self.db_path))
        self.allowed = None if project_ids is None else tuple(dict.fromkeys(project_ids))
        if self.allowed is not None:
            if not self.allowed:
                raise ValueError("Укажите хотя бы один --project")
            for project_id in self.allowed:
                self._project(project_id)

    def _registered_companions(self) -> Dict[str, Any]:
        # The DB index is the registration authority. ProjectStore materializes each manifest,
        # so cross-check its id and root against the index before allowing an MCP-selected id.
        with self.projects.db_manager.get_connection() as conn:
            registered = {row["project_id"]: Path(row["root_path"]).resolve()
                          for row in conn.execute("SELECT project_id, root_path FROM projects_index")}
        found = {}
        for project in self.projects.list_projects():
            if getattr(project, "metadata", {}).get("layout") != "companion":
                continue
            companion = registered.get(project.id)
            if companion is None or Path(project.root_path).resolve() != companion:
                continue
            manifest = companion / ".buildbible" / "project.json"
            if not manifest.is_file():
                continue
            metadata = ch._read_json(manifest, {})
            manifest_root = metadata.get("root_path")
            if (metadata.get("id") != project.id or
                    not isinstance(manifest_root, str) or not manifest_root or
                    Path(manifest_root).resolve() != companion):
                continue
            found[project.id] = (project, companion)
        if self.allowed is not None:
            found = {project_id: entry for project_id, entry in found.items() if project_id in self.allowed}
        return found

    def _project(self, project_id: str):
        if not isinstance(project_id, str) or not project_id:
            raise ValueError("Укажи project_id из list_projects")
        if self.allowed is not None and project_id not in self.allowed:
            raise ValueError(f"Проект {project_id!r} не разрешён этой MCP-связи")
        entry = self._registered_companions().get(project_id)
        if entry is None:
            raise ValueError(f"Нет подключённого проекта-спутника с id {project_id!r}")
        return entry

    def list_projects(self) -> str:
        found = self._registered_companions()
        rows = []
        for project_id, (project, companion) in sorted(found.items(), key=lambda item: _norm(item[1][0].name)):
            try:
                product = jobs.product_of(companion)
            except (OSError, ValueError):
                product = None
            rows.append({"project_id": project_id, "name": project.name,
                         "description": project.description, "kind": str(project.kind),
                         "has_product_source": product is not None})
        return json.dumps({"projects": rows}, ensure_ascii=False, separators=(",", ":"))

    def _load_operations(self) -> None:
        jobs.load_operations(self.state_dir)

    def search_tools(self, query: str, limit: int = 30) -> str:
        """Search machine-level catalog entries and configured runtimes without starting them."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit должен быть целым числом от 1 до 100")
        catalog = []
        catalog_overview = services.catalog_overview(self.state_dir)
        for item in catalog_overview:
            found = item.get("found")
            path = found if isinstance(found, str) else None
            registered = item.get("registered", [])
            if not path and not registered:
                continue
            searchable = " ".join((item.get("id", ""), item.get("title", ""), item.get("kind", ""),
                                   item.get("gives", ""), item.get("notes", ""), path or "",
                                   *registered))
            matches = _matched_query_terms(query, searchable) if _norm(query) else 0
            if _norm(query) and not matches:
                continue
            catalog.append({"id": item["id"], "title": item["title"], "kind": item["kind"],
                            "description": item["gives"], "installed": bool(found),
                            "registered": bool(registered), "path": path,
                            "found": bool(found), "builtin": bool(item.get("builtin")),
                            "registered_as": registered})

        registered_services = services.registered(self.state_dir)
        catalog_ids = {item["id"] for item in catalog_overview}
        custom_services = []
        for ident, spec in registered_services.items():
            if spec.get("catalog") in catalog_ids:
                continue
            start = spec.get("start") or {}
            executable = spec.get("path") or (start.get("argv") or [None])[0]
            safe_executable = None
            if isinstance(executable, str) and executable:
                candidate = Path(executable)
                if (candidate.is_absolute() and not executable.startswith(("\\\\", "//"))
                        and "://" not in executable and not any(ord(char) < 32 for char in executable)):
                    safe_executable = executable
            title = spec.get("title", ident)
            searchable = " ".join((ident, str(title), safe_executable or ""))
            if _norm(query) and not _matched_query_terms(query, searchable):
                continue
            custom_services.append({"id": ident, "name": title,
                                    "executable": safe_executable, "registered": True})

        runtimes = []
        for ident, values in services.runtimes(self.state_dir).items():
            safe_paths, safe_metadata = {}, {}
            for key, value in values.items():
                if not isinstance(key, str) or _SECRET_FIELD.search(key):
                    continue
                key_norm = key.casefold()
                if key_norm in _RUNTIME_PATH_FIELDS and isinstance(value, str):
                    path = Path(value)
                    if (path.is_absolute() and not value.startswith(("\\\\", "//"))
                            and "://" not in value
                            and not any(ord(char) < 32 for char in value)):
                        safe_paths[key] = value
                elif key_norm in _SAFE_VERSION_FIELDS and isinstance(value, str) and _VERSION.fullmatch(value):
                    safe_metadata[key] = value
            searchable = " ".join((ident, *safe_paths.keys(), *safe_paths.values(), *safe_metadata.values()))
            matches = _matched_query_terms(query, searchable) if _norm(query) else 0
            if _norm(query) and not matches:
                continue
            runtimes.append({"id": ident, "paths": safe_paths, **safe_metadata})

        catalog.sort(key=lambda row: (_norm(row["title"]), row["id"]))
        runtimes.sort(key=lambda row: row["id"])
        custom_services.sort(key=lambda row: row["id"])
        return json.dumps({"query": query, "catalog_tools": catalog[:limit],
                           "registered_services": custom_services[:limit], "runtimes": runtimes[:limit]},
                          ensure_ascii=False, separators=(",", ":"))

    def machine_tools(self, kind: str = "", status: str = "", project_id: str = "", text: str = "",
                      limit: int = 100) -> str:
        """The machine's tool registry (the same one the Studio shows), one compact line per tool.
        A connection limited to some projects sees only those project ids in the usage column."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit должен быть целым числом от 1 до 500")
        if project_id:
            self._project(project_id)
        if machine_tools.load(self.state_dir) is None:
            # «Not built» would send the agent to the owner for a read-only fact: build it, as the Studio does.
            machine_tools.rebuild(self.state_dir, machine_tools.connected_projects(self.db_path))
        found = machine_tools.query(self.state_dir, kind=kind, status=status, project=project_id, text=text,
                                    limit=limit, search_paths=False)
        lines = [f"MACHINE-TOOLS built {str(found['built_at'])[:16]} matched {found['matched']} "
                 f"shown {found['shown']} | kinds: {', '.join(found['kinds'])} | statuses: {', '.join(found['statuses'])}"]
        for row in found["tools"]:
            used = [p for p in row.get("projects", []) if self.allowed is None or p in self.allowed]
            lines.append(f"{row['kind']} {row['status']} {row['id'].split(':', 1)[1]} | {row['title']}"
                         + (f" | {','.join(used[:8])}" if used else ""))
        return "\n".join(lines)

    def search_operations(self, project_id: Optional[str] = None, query: str = "", operation_id: str = "",
                          title: str = "", tag: str = "", description: str = "",
                          limit: int = 30) -> str:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit должен быть целым числом от 1 до 100")
        self._load_operations()
        projects = self._registered_companions()
        if project_id is not None:
            projects = {project_id: self._project(project_id)}

        q = _norm(query)
        id_filter, title_filter = _norm(operation_id), _norm(title)
        tag_filter, description_filter = _norm(tag), _norm(description)
        rows = []
        for current_id, (project, companion) in projects.items():
            product = jobs.product_of(companion)
            described = jobs.describe_operations(
                product, scoped=True, companion=companion, state_dir=self.state_dir)
            by_operation: Dict[str, List[Dict[str, str]]] = {}
            for tool in jobs.describe_tools(product):
                for op_id in tool["operations"]:
                    by_operation.setdefault(op_id, []).append({"id": tool["id"], "title": tool["title"],
                                                                "about": tool["about"]})
            for detail in described:
                op_id = detail["id"]
                operation = jobs.OPERATIONS[op_id]
                about = detail["about"]
                tags = _operation_tags(operation, about)
                searchable = " ".join((op_id, detail["title"], about, *tags,
                                       *detail["inputs"], *detail["outputs"], *detail["labels"].values()))
                query_matches = _matched_query_terms(query, searchable) if q else 0
                if q and not query_matches:
                    continue
                if id_filter and id_filter not in _norm(op_id):
                    continue
                if title_filter and title_filter not in _norm(detail["title"]):
                    continue
                if tag_filter and not _matched_query_terms(tag_filter, " ".join(tags)):
                    continue
                if description_filter and description_filter not in _norm(about):
                    continue
                row = {"project_id": current_id, "project_name": project.name,
                       "id": op_id, "title": detail["title"], "description": about,
                       "tags": tags, "inputs": detail["inputs"], "outputs": detail["outputs"],
                       "optional_inputs": detail["optional"], "labels": detail["labels"],
                       "params_schema": detail["params"], "problem": detail["problem"],
                       "workbenches": by_operation.get(op_id, []), "_query_matches": query_matches}
                if "version" in detail:
                    row["version"] = detail["version"]
                rows.append(row)
        rows.sort(key=lambda row: (-row["_query_matches"], _norm(row["title"]), row["id"]))
        for row in rows:
            row.pop("_query_matches", None)
        return json.dumps({"project_id": project_id, "operations": rows[:limit],
                           "total": len(rows), "load_errors": jobs.LOAD_ERRORS},
                          ensure_ascii=False, separators=(",", ":"))

    def list_assets(self, project_id: str) -> str:
        _, companion = self._project(project_id)
        return json.dumps({"project_id": project_id, "assets": with_news(companion, jobs.list_assets(companion))},
                          ensure_ascii=False, separators=(",", ":"))

    def import_asset(self, project_id: str, asset: str, path: str, source: str = "product",
                     binding: Optional[Dict[str, Any]] = None) -> str:
        _, companion = self._project(project_id)
        options = {"binding": binding} if binding is not None else {}
        done = jobs.import_asset(companion, self.by, asset, source, path, **options)
        return json.dumps({"project_id": project_id, "asset": done["asset"], "sha256": done["sha"],
                           "file": done["file"]}, ensure_ascii=False, separators=(",", ":"))

    def tool_help(self, project_id: str, tool: str = "", operation: str = "") -> str:
        _, companion = self._project(project_id)
        self._load_operations()
        text = tool_guides.help_text(companion, self.state_dir, tool, operation)
        gone = [name for name in PROJECT_SERVER_ONLY if re.search(rf"\b{name}\b", text)]
        return text + (f"\n\n## Чего нет в этом подключении\n{', '.join(gone)} — есть только у сервера самого проекта. Здесь "
                       "работай через use_tool, search_operations и файлы на этом компьютере." if gone else "")

    def use_tool(self, project_id: str, tool: str, action: str, payload: Optional[Dict[str, Any]] = None) -> str:
        _, companion = self._project(project_id)
        self._load_operations()
        return tool_guides.use(companion, self.agent, tool, action, payload, self.state_dir)

    def keep_output(self, project_id: str, job_id: str, output: str, asset: str,
                    binding: Optional[Dict[str, Any]] = None) -> str:
        _, companion = self._project(project_id)
        self._load_operations()
        options = {"binding": binding} if binding is not None else {}
        done = jobs.keep_output(companion, self.by, job_id, output, asset, **options)
        return json.dumps({"project_id": project_id, "asset": done["asset"], "sha256": done["sha"], "file": done["file"],
                           "item_key": f"companion:{done['file']}",
                           **({"resource_warning": done["resource_warning"]} if done.get("resource_warning") else {})},
                          ensure_ascii=False, separators=(",", ":"))

    def start_job(self, project_id: str, operation: str, inputs: Optional[Dict[str, str]] = None,
                  params: Optional[Dict[str, Any]] = None, key: Optional[str] = None,
                  version: Optional[int] = None, binding: Optional[Dict[str, Any]] = None,
                  thing: Optional[str] = None) -> str:
        _, companion = self._project(project_id)
        self._load_operations()
        product = jobs.product_of(companion)
        allowed = {row["id"]: row for row in jobs.describe_operations(
            product, scoped=True, companion=companion, state_dir=self.state_dir)}
        detail = allowed.get(operation)
        if detail is None:
            raise ValueError(f"Операция {operation!r} не зарегистрирована для проекта {project_id!r}")
        expected_version = detail.get("version")
        if expected_version is not None and version != expected_version:
            raise ValueError(f"Передайте актуальную version={expected_version} для операции {operation!r}")
        if expected_version is None and version is not None:
            raise ValueError(f"Операция {operation!r} не имеет версии")
        options = {"key": key, "state_dir": self.state_dir, "version": version, "background": True}
        if binding is not None:
            options["binding"] = binding
        if thing is not None:
            options["origin"] = {"thing": thing}
        state = jobs.start_job(companion, self.by, operation, inputs or {}, params or {}, **options)
        return self._job_summary(project_id, state)

    @staticmethod
    def _job_summary(project_id: str, state: Dict[str, Any]) -> str:
        result = {key: state.get(key) for key in ("id", "operation", "status", "by", "progress",
                                                    "outputs", "error", "finished", "receipt")}
        result["project_id"] = project_id
        return json.dumps(result, ensure_ascii=False, separators=(",", ":"))

    def job_status(self, project_id: str, job_id: str) -> str:
        _, companion = self._project(project_id)
        jobs.recover_jobs(companion)
        return self._job_summary(project_id, jobs.job_state(companion, job_id))

    def cancel_job(self, project_id: str, job_id: str) -> str:
        _, companion = self._project(project_id)
        state = jobs.job_state(companion, job_id)
        if state.get("by") != self.by:
            raise ValueError(f"Задание {job_id!r} запустил не этот агент")
        return self._job_summary(project_id, jobs.cancel_job(companion, self.by, job_id))

    def read_job_output(self, project_id: str, job_id: str, output: str) -> str:
        _, companion = self._project(project_id)
        state = jobs.job_state(companion, job_id)
        if state.get("status") != "preview":
            raise ValueError("Результат можно читать после завершения задания со статусом preview")
        produced = (state.get("outputs") or {}).get(output)
        if not isinstance(produced, dict) or not isinstance(produced.get("file"), str):
            raise ValueError(f"У задания {job_id!r} нет результата {output!r}")
        root = (companion / "jobs" / job_id).resolve()
        target = safe_resolve_path(root, produced["file"])
        if target.suffix.lower() not in _TEXT_SUFFIXES:
            raise ValueError(f"Это не текст, через MCP его не прочитать. Открой файл на этом компьютере: {target}")
        with target.open("rb") as handle:
            data = handle.read(_MAX_RESULT_BYTES + 1)
        if len(data) > _MAX_RESULT_BYTES:
            raise ValueError(f"Текстовый результат больше {_MAX_RESULT_BYTES} байт; открой его в BuildBible")
        digest = hashlib.sha256(data).hexdigest()
        if digest != produced.get("sha"):
            raise ValueError("Файл результата изменился после завершения задания")
        text = data.decode("utf-8-sig")
        if target.suffix.lower() == ".json":
            try:
                content: Any = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError("JSON-результат повреждён и не может быть передан как JSON") from exc
        else:
            content = text
        return json.dumps({"project_id": project_id, "job_id": job_id, "output": output,
                           "sha256": digest, "content": content}, ensure_ascii=False,
                          separators=(",", ":"))


def build_server(agent: str, project_ids: Optional[Sequence[str]] = None):
    workbench = ProfileWorkbench(agent, project_ids)
    workbench._load_operations()
    server = _server_class()(name="buildbible-profile", instructions=(
        "Start with agent_entry to learn the scope and available workflow. "
        "This MCP connection uses one local BuildBible profile across this computer. search_tools searches "
        "machine-level catalog entries and runtimes; machine_tools lists everything on this computer in one "
        "registry; list_projects shows registered companions. Before working with a tool of BuildBible (animation, "
        "review board, textures and others) read its memo: tool_help lists the tools of a project and tells how to work "
        "with one, in the owner's words too; use_tool does its actions. "
        "search_operations can search all projects or one project. Use the returned project_id explicitly "
        "for asset and job calls. Project files are read-only; import_asset copies one registered source "
        "file into the companion. Search operations before start_job. Jobs run in this MCP process for the "
        "pilot, so keep this connection alive until they finish. Use job_status and read_job_output to "
        "receive bounded text or JSON results; keep_output keeps a made file as an asset for the next job. "
        "Pass binding={code,stage,role,step?,output?,note?,title?} to import_asset, start_job or keep_output "
        "to attach a result to movement review; pipeline bindings require a step id and multi-output jobs require output."
    ))

    from .mcp_presence import ObservedTools
    transport = server
    server = ObservedTools(transport, agent, workbench=workbench)

    @server.tool()
    @_explained
    def agent_entry(project_id: Optional[str] = None, task_id: Optional[str] = None) -> str:
        """FIRST CALL. Versioned BuildBible entry: scoped projects and available tools, no task permissions."""
        from .agent_entry import profile_entry, render
        projects = json.loads(workbench.list_projects())["projects"]
        return render(profile_entry(agent, projects, project_id=project_id, task_id=task_id))

    @server.tool()
    @_explained
    def list_projects() -> str:
        """List registered companion projects available to this profile connection."""
        return workbench.list_projects()

    @server.tool()
    @_explained
    def search_tools(query: str, limit: int = 30) -> str:
        """Search host-level catalog programs and configured runtimes by id, title, description or path.
        Read-only: returns installation/registration status and safe runtime paths, never secret values."""
        return workbench.search_tools(query, limit)

    @server.tool()
    @_explained
    def machine_tools(kind: str = "", status: str = "", project_id: str = "", text: str = "",
                      limit: int = 100) -> str:
        """Everything on this computer in one registry: programs, the owner's services, model runtimes,
        tool operations, agent clients, command-line tools, skills, BuildBible stubs and ready-made candidates.
        One line per tool: kind, status, id, title, projects that use it. Filter by kind, status, project_id
        or words. Read-only; nothing is installed or started."""
        return workbench.machine_tools(kind, status, project_id, text, limit)

    @server.tool()
    @_explained
    def search_operations(project_id: Optional[str] = None, query: str = "", operation_id: str = "",
                          title: str = "", tag: str = "", description: str = "",
                          limit: int = 30) -> str:
        """Search registered operations by id, title, searchable tag or description. Omit project_id to
        search across all registered companions. Returns project_id with each JSON record, input/output
        names and the parameter JSON Schema; pass that id explicitly to start_job. Tags are explicit
        extension tags when provided, plus searchable terms derived from the operation contract."""
        return workbench.search_operations(project_id, query, operation_id, title, tag, description, limit)

    @server.tool()
    @_explained
    def list_assets(project_id: str) -> str:
        """List the project's immutable asset revisions usable as operation inputs."""
        return workbench.list_assets(project_id)

    @server.tool()
    @_explained
    def import_asset(project_id: str, asset: str, path: str, source: str = "product",
                     binding: Optional[Dict[str, Any]] = None) -> str:
        """Copy one file from a registered source into the companion and return its asset@sha256 reference.
        path is relative to source; absolute paths and unregistered sources are not accepted. Optional binding attaches it to movement review."""
        if binding is None:
            return workbench.import_asset(project_id, asset, path, source)
        return workbench.import_asset(project_id, asset, path, source, binding)

    @server.tool()
    @_explained
    def tool_help(project_id: str, tool: str = "", operation: str = "") -> str:
        """How the tools of BuildBible work, with the owner's own words about them. Without ``tool``: one line for
        each tool. ``tool``: its memo, read it before you use the tool. ``operation``: every parameter and engine."""
        return workbench.tool_help(project_id, tool, operation)

    @server.tool()
    @_explained
    def use_tool(project_id: str, tool: str, action: str, payload: Optional[Dict[str, Any]] = None) -> str:
        """Do an action a tool opened to agents; tool_help names them with their fields. Signs with your name."""
        return workbench.use_tool(project_id, tool, action, payload)

    @server.tool()
    @_explained
    def keep_output(project_id: str, job_id: str, output: str, asset: str,
                    binding: Optional[Dict[str, Any]] = None) -> str:
        """Keep an output of a finished job that makes new files as a new asset, so the next job can take it. Optional binding attaches the kept output to movement review."""
        if binding is None:
            return workbench.keep_output(project_id, job_id, output, asset)
        return workbench.keep_output(project_id, job_id, output, asset, binding)

    @server.tool()
    @_explained
    def start_job(project_id: str, operation: str, inputs: Optional[Dict[str, str]] = None,
                  params: Optional[Dict[str, Any]] = None, key: Optional[str] = None,
                  version: Optional[int] = None, binding: Optional[Dict[str, Any]] = None,
                  thing: Optional[str] = None) -> str:
        """Start one registered operation asynchronously on exact asset@sha256 inputs. Reusing key makes
        an identical request idempotent. Pass version from search_operations for versioned operations. Pass thing to link outputs with declared roles to that project's card.
        Optional binding attaches a selected output to a movement or resource."""
        if thing is not None:
            return workbench.start_job(project_id, operation, inputs, params, key, version, binding, thing)
        if binding is None:
            return workbench.start_job(project_id, operation, inputs, params, key, version)
        return workbench.start_job(project_id, operation, inputs, params, key, version, binding)

    @server.tool()
    @_explained
    def job_status(project_id: str, job_id: str) -> str:
        """Read status and progress of a job stored in this project's companion."""
        return workbench.job_status(project_id, job_id)

    @server.tool()
    @_explained
    def read_job_output(project_id: str, job_id: str, output: str) -> str:
        """Read a completed text or JSON output up to 64 KiB, after verifying its recorded SHA-256."""
        return workbench.read_job_output(project_id, job_id, output)

    @server.tool()
    @_explained
    def cancel_job(project_id: str, job_id: str) -> str:
        """Cancel only a job started by this agent through this project connection."""
        return workbench.cancel_job(project_id, job_id)

    return transport


def serve(agent: str, project_ids: Optional[Sequence[str]] = None) -> None:
    build_server(agent, project_ids).run("stdio")
