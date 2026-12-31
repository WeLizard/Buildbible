"""Standard Project Kits and templating for BuildBible."""
from __future__ import annotations

from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class KitTemplateFile(BaseModel):
    relative_path: str
    content_template: str
    is_protected: bool = False  # If True, never overwrite if modified


class ProjectKit(BaseModel):
    kit_id: str
    name: str
    version: str = "1.0.0"
    description: str
    standard_directories: List[str] = Field(default_factory=list)
    template_files: List[KitTemplateFile] = Field(default_factory=list)
    required_capabilities: List[str] = Field(default_factory=list)


# --- Built-in Kit Definitions ---

DOC_CORE_KIT = ProjectKit(
    kit_id="doc_core",
    name="Базовый комплект документов",
    description="Базовая структура документов проекта: цели, решения, задачи и правила.",
    standard_directories=[
        "docs",
        "docs/decisions",
        "docs/status"
    ],
    template_files=[
        KitTemplateFile(
            relative_path="README.md",
            content_template="# {project_name}\n\n{project_description}\n\n## Назначение\nОпишите назначение и границы проекта.\n",
            is_protected=True
        ),
        KitTemplateFile(
            relative_path="AGENTS.md",
            content_template="# Инструкции для агентов\n\nПроект: {project_name}\n\n## Правила работы\n- Перед началом выполнения задачи ознакомьтесь с актуальным планом.\n- Фиксируйте промежуточные результаты и критерии приёмки.\n",
            is_protected=True
        ),
        KitTemplateFile(
            relative_path="TASKS.md",
            content_template="# TASKS\n\nСтатусы: `[ ]` backlog, `[~]` in progress, `[x]` done, `[!]` blocked.\n\n## 1. Текущий этап\n\n- [ ] **Инициализация проекта.** Базовая настройка завершена.\n",
            is_protected=True
        )
    ]
)

CODE_APP_KIT = ProjectKit(
    kit_id="code_app",
    name="Комплект программного приложения",
    description="Стандартная структура для разработки ПО: исходный код, тесты и сборка.",
    standard_directories=[
        "src",
        "tests",
        "scripts"
    ],
    template_files=[
        KitTemplateFile(
            relative_path="tests/test_smoke.py",
            content_template="def test_project_smoke():\n    assert True\n",
            is_protected=False
        )
    ]
)

BOT_SERVICE_KIT = ProjectKit(
    kit_id="bot_service",
    name="Комплект бота / сервиса",
    description="Структура для сервисов, ботов и интеграционных шлюзов.",
    standard_directories=[
        "src/handlers",
        "src/adapters",
        "config"
    ],
    template_files=[
        KitTemplateFile(
            relative_path="config/config.example.json",
            content_template='{{\n  "service_name": "{project_name}",\n  "port": 8080\n}}\n',
            is_protected=False
        )
    ]
)

GAME_3D_KIT = ProjectKit(
    kit_id="game_3d",
    name="Комплект 3D / Персонажи и Анимация",
    description="Структура для 3D-моделей, персонажей, ригов, анимаций и ComfyUI текстур.",
    standard_directories=[
        "art/models",
        "art/textures",
        "art/rigs",
        "art/animations",
        "docs/art"
    ],
    template_files=[
        KitTemplateFile(
            relative_path="docs/art/CHARACTER_PIPELINE.md",
            content_template="# 3D Pipeline: {project_name}\n\nПравила масштаба, осей и экспорта в Blender/Unity/Mixar.\n",
            is_protected=True
        )
    ]
)

CAD_PRINT_KIT = ProjectKit(
    kit_id="cad_print",
    name="Комплект CAD и 3D-печати",
    description="Структура для CAD-деталей (SolidWorks, FreeCAD), профилей филамента и пресетов слайсера.",
    standard_directories=[
        "cad/parts",
        "cad/assemblies",
        "cad/drawings",
        "slicer_profiles",
        "docs/manufacturing"
    ],
    template_files=[
        KitTemplateFile(
            relative_path="docs/manufacturing/PRINT_GUIDE.md",
            content_template="# Регламент печати: {project_name}\n\nМатериалы, усадка, допуски и режимы слайсера.\n",
            is_protected=True
        )
    ]
)

RESEARCH_KB_KIT = ProjectKit(
    kit_id="research_kb",
    name="Комплект Исследований и Базы знаний",
    description="Организация досье, пайплайнов, заметок и исследовательских материалов.",
    standard_directories=[
        "knowledge",
        "references",
        "experiments",
        "docs/briefs"
    ],
    template_files=[
        KitTemplateFile(
            relative_path="knowledge/INDEX.md",
            content_template="# База знаний: {project_name}\n\nКлючевые источники, ссылки и проверенные факты.\n",
            is_protected=True
        )
    ]
)

MEDIA_AUDIO_KIT = ProjectKit(
    kit_id="media_audio",
    name="Комплект Медиа, Звука и Видео",
    description="Генерация звука и музыки, видеореференсы, звуковые эффекты и монтаж.",
    standard_directories=[
        "media/audio",
        "media/video_refs",
        "media/sfx",
        "docs/media"
    ],
    template_files=[
        KitTemplateFile(
            relative_path="docs/media/SOUND_PALETTE.md",
            content_template="# Звуковая палитра: {project_name}\n\nТональность, музыкальные темы и звуковые эффекты.\n",
            is_protected=True
        )
    ]
)

AVAILABLE_KITS: Dict[str, ProjectKit] = {
    DOC_CORE_KIT.kit_id: DOC_CORE_KIT,
    CODE_APP_KIT.kit_id: CODE_APP_KIT,
    BOT_SERVICE_KIT.kit_id: BOT_SERVICE_KIT,
    GAME_3D_KIT.kit_id: GAME_3D_KIT,
    CAD_PRINT_KIT.kit_id: CAD_PRINT_KIT,
    RESEARCH_KB_KIT.kit_id: RESEARCH_KB_KIT,
    MEDIA_AUDIO_KIT.kit_id: MEDIA_AUDIO_KIT,
}


def get_kit(kit_id: str) -> Optional[ProjectKit]:
    return AVAILABLE_KITS.get(kit_id)
