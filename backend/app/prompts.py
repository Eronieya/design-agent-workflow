from pathlib import Path

from .config import DOCS_PORT, ICONS_PACKAGE, LIBRARY_PACKAGE

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "prompts" / "component-authoring.md"


def render_task_prompt(component: str, figma_link: str, layers: str) -> str:
    text = TEMPLATE_PATH.read_text(encoding="utf-8")
    return (
        text.replace("{componentName}", component)
        .replace("{figmaLink}", figma_link)
        .replace("{layersName}", layers)
        .replace("{packageName}", LIBRARY_PACKAGE)
        .replace("{iconsPackage}", ICONS_PACKAGE)
        .replace("{docsPort}", str(DOCS_PORT))
    )
