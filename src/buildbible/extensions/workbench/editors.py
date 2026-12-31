"""Register local editors without loading numerical libraries or launching any service."""
from pathlib import Path

from ...onboarding import jobs

ROOT = Path(__file__).resolve().parents[1]
GUIDES = Path(__file__).parent / "guides"


def _projection(companion):
    from ..editor_studio.routes import create_router
    return create_router(companion)


def _tileforge(companion):
    from ..tileforge.routes import create_router
    return create_router(companion)


def configure(state_dir):
    ui = ROOT / "editor_studio" / "ui"
    for name, title, about, folder, factory, former in (
        ("font-viewer", "Шрифты", "Разделить лист на объекты SVG и сравнить шрифты на своём тексте.",
         ROOT.parent / "web" / "tools" / "font-viewer", None, "font-viewer"),
        ("projection", "Projection Studio", "Перенести рисунок с ракурса модели на её текстуру.",
         ui / "projection", _projection, "projection-studio"),
        ("texturelab", "TextureLab Studio", "Редактировать текстуры модели кистью и масками.",
         ui / "texturelab", None, "texturelab-studio"),
        ("tilelab", "TileLab", "Нарисовать рельеф плитки и сохранить карту высот.",
         ui / "tilelab", None, "tilelab"),
        ("tileforge", "TileForge", "Собрать раскладку и карты материала по рецепту.",
         ROOT / "tileforge" / "ui", _tileforge, "tileforge"),
    ):
        jobs.register_tool(jobs.Tool(
            id=name, title=title, about=about, operations=[], ui_dir=folder, guide=GUIDES / (name + ".md"),
            replaces_services=(former,), release_on_close=True, editor_router=factory,
            resource_formats=("glb",) if name == "projection" else ()))
    return []
