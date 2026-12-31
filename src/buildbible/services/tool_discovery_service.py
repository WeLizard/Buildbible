"""Local tool discovery and execution service for BuildBible."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field

from ..storage.safe_io import is_inside


class ToolInfo(BaseModel):
    tool_id: str
    name: str
    category: str  # '3d' | 'vcs' | 'runtime' | 'media'
    binary_name: str
    executable_path: Optional[str] = None
    is_available: bool = False
    status: str = "unavailable"  # 'found' | 'configured' | 'reachable' | 'verified' | 'unavailable' | 'error'
    version: Optional[str] = None
    error_detail: Optional[str] = None
    description: str = ""
    capabilities: List[str] = Field(default_factory=list)
    verified_capabilities: List[str] = Field(default_factory=list)


class ToolExecutionResult(BaseModel):
    tool_id: str
    command: List[str]
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    is_success: bool


KNOWN_TOOLS_SPEC = [
    {
        "tool_id": "blender",
        "name": "Blender 3D",
        "category": "3d",
        "binary_name": "blender",
        "description": "3D-моделирование, анимация, риггинг и рендеринг",
        "capabilities": ["mesh_edit", "rigging", "animation", "gltf_export", "fbx_export"],
        "known_paths": [
            r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 4.1\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 4.0\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 3.6\blender.exe",
        ],
        "version_flag": "--version",
    },
    {
        "tool_id": "git",
        "name": "Git VCS",
        "category": "vcs",
        "binary_name": "git",
        "description": "Контроль версий репозиториев и отслеживание изменений",
        "capabilities": ["vcs", "branching", "commits", "diff"],
        "known_paths": [
            r"C:\Program Files\Git\cmd\git.exe",
            r"C:\Program Files\Git\bin\git.exe",
        ],
        "version_flag": "--version",
    },
    {
        "tool_id": "python",
        "name": "Python Runtime",
        "category": "runtime",
        "binary_name": "python",
        "description": "Интерпретатор Python для скриптов, раннеров и тестов",
        "capabilities": ["scripting", "pytest", "data_processing", "fastapi"],
        "known_paths": [],
        "version_flag": "--version",
    },
    {
        "tool_id": "node",
        "name": "Node.js Runtime",
        "category": "runtime",
        "binary_name": "node",
        "description": "Среда исполнения JavaScript / TypeScript и MCP серверов",
        "capabilities": ["mcp", "npm", "web_tools", "typescript"],
        "known_paths": [
            r"C:\Program Files\nodejs\node.exe",
        ],
        "version_flag": "--version",
    },
    {
        "tool_id": "ffmpeg",
        "name": "FFmpeg Media",
        "category": "media",
        "binary_name": "ffmpeg",
        "description": "Обработка видеопотоков, захват кадров и аудио-конвертация",
        "capabilities": ["video_transcode", "frame_capture", "audio_convert"],
        "known_paths": [
            r"C:\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        ],
        "version_flag": "-version",
    },
]


class ToolDiscoveryService:
    def __init__(self):
        self._tools: Dict[str, ToolInfo] = {}
        self.detect_all_tools()

    def _probe_capabilities(self, tool_id: str, exe_path: str, declared_caps: List[str]) -> List[str]:
        verified = []
        if tool_id == "python":
            for cap in declared_caps:
                if cap == "pytest":
                    try:
                        res = subprocess.run([exe_path, "-c", "import pytest"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
                        if res.returncode == 0:
                            verified.append("pytest")
                    except Exception:
                        pass
                elif cap == "fastapi":
                    try:
                        res = subprocess.run([exe_path, "-c", "import fastapi"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
                        if res.returncode == 0:
                            verified.append("fastapi")
                    except Exception:
                        pass
                elif cap in ("scripting", "data_processing"):
                    verified.append(cap)
        elif tool_id == "git":
            verified.extend(declared_caps)
        else:
            verified.extend(declared_caps)
        return verified

    def detect_all_tools(self) -> List[ToolInfo]:
        """Scans the system environment and known paths for installed software."""
        self._tools.clear()

        for spec in KNOWN_TOOLS_SPEC:
            tool_id = spec["tool_id"]
            binary_name = spec["binary_name"]
            found_path = shutil.which(binary_name)

            if not found_path:
                for alt_path in spec.get("known_paths", []):
                    if os.path.exists(alt_path):
                        found_path = alt_path
                        break

            version = None
            is_available = False
            status = "unavailable"
            error_detail = None
            verified_caps: List[str] = []

            if found_path:
                try:
                    res = subprocess.run(
                        [found_path, spec["version_flag"]],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        timeout=5,
                        check=False,
                    )
                    if res.returncode == 0:
                        out = (res.stdout or res.stderr).strip().splitlines()
                        if out:
                            version = out[0].strip()
                        is_available = True
                        status = "verified"
                        verified_caps = self._probe_capabilities(tool_id, found_path, spec.get("capabilities", []))
                    else:
                        is_available = False
                        status = "error"
                        error_detail = f"Version check returned non-zero code {res.returncode}: {res.stderr.strip() or res.stdout.strip()}"
                except Exception as ex:
                    is_available = False
                    status = "error"
                    error_detail = str(ex)

            info = ToolInfo(
                tool_id=tool_id,
                name=spec["name"],
                category=spec["category"],
                binary_name=binary_name,
                executable_path=found_path,
                is_available=is_available,
                status=status,
                version=version,
                error_detail=error_detail,
                description=spec["description"],
                capabilities=spec["capabilities"],
                verified_capabilities=verified_caps,
            )
            self._tools[tool_id] = info

        return list(self._tools.values())

    def list_tools(self) -> List[ToolInfo]:
        return list(self._tools.values())

    def get_tool(self, tool_id: str) -> Optional[ToolInfo]:
        return self._tools.get(tool_id)

    def execute_tool(
        self,
        tool_id: str,
        args: List[str],
        cwd: Optional[str] = None,
        timeout_seconds: int = 30,
        extra_env: Optional[Dict[str, str]] = None,
        project_root: Optional[str] = None,
        max_output_bytes: int = 500_000,
    ) -> ToolExecutionResult:
        """Executes a discovered tool within an isolated working directory with boundary and temp controls."""
        tool = self.get_tool(tool_id)
        if not tool or not tool.is_available or not tool.executable_path:
            return ToolExecutionResult(
                tool_id=tool_id,
                command=[tool_id] + args,
                exit_code=-1,
                stdout="",
                stderr=f"Инструмент '{tool_id}' не обнаружен или недоступен.",
                duration_ms=0,
                is_success=False,
            )

        cmd = [tool.executable_path] + args
        env = os.environ.copy()
        if extra_env:
            env.update(extra_env)

        # Scoping to project boundaries
        work_dir = cwd
        if project_root:
            root_p = Path(project_root).resolve()
            if cwd:
                cwd_p = Path(cwd).resolve()
                if not is_inside(cwd_p, root_p):
                    return ToolExecutionResult(
                        tool_id=tool_id,
                        command=cmd,
                        exit_code=-1,
                        stdout="",
                        stderr=f"Рабочая директория '{cwd}' выходит за пределы проекта '{project_root}'.",
                        duration_ms=0,
                        is_success=False,
                    )
                work_dir = str(cwd_p)
            else:
                work_dir = str(root_p)

            # Isolated TEMP / TMP redirection inside project
            temp_dir = root_p / ".buildbible" / "temp"
            temp_dir.mkdir(parents=True, exist_ok=True)
            env["TEMP"] = str(temp_dir)
            env["TMP"] = str(temp_dir)

        start_time = time.time()
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=work_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            try:
                stdout, stderr = proc.communicate(timeout=timeout_seconds)
                exit_code = proc.returncode
            except subprocess.TimeoutExpired:
                from ..core.process_utils import terminate_process
                terminate_process(proc.pid)
                proc.communicate()
                duration_ms = int((time.time() - start_time) * 1000)
                return ToolExecutionResult(
                    tool_id=tool_id,
                    command=cmd,
                    exit_code=-2,
                    stdout="",
                    stderr=f"Таймаут выполнения команды ({timeout_seconds}s превышен).",
                    duration_ms=duration_ms,
                    is_success=False,
                )

            # Cap output sizes
            if len(stdout) > max_output_bytes:
                stdout = stdout[:max_output_bytes] + "\n[... output truncated ...]"
            if len(stderr) > max_output_bytes:
                stderr = stderr[:max_output_bytes] + "\n[... output truncated ...]"

            duration_ms = int((time.time() - start_time) * 1000)
            return ToolExecutionResult(
                tool_id=tool_id,
                command=cmd,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration_ms,
                is_success=(exit_code == 0),
            )
        except Exception as ex:
            duration_ms = int((time.time() - start_time) * 1000)
            return ToolExecutionResult(
                tool_id=tool_id,
                command=cmd,
                exit_code=-3,
                stdout="",
                stderr=str(ex),
                duration_ms=duration_ms,
                is_success=False,
            )
