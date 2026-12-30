from pathlib import Path

from . import config

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "prompts" / "component-authoring.md"
VERIFY_TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "prompts" / "verify-stage.md"


def render_task_prompt(component: str, figma_link: str, layers: str) -> str:
    text = TEMPLATE_PATH.read_text(encoding="utf-8")
    return (
        text.replace("{componentName}", component)
        .replace("{figmaLink}", figma_link)
        .replace("{layersName}", layers)
        .replace("{packageName}", config.LIBRARY_PACKAGE)
        .replace("{iconsPackage}", config.ICONS_PACKAGE)
        .replace("{docsPort}", str(config.DOCS_PORT))
    )


def render_verify_prompt(component: str, figma_link: str, layers: str) -> str:
    text = VERIFY_TEMPLATE_PATH.read_text(encoding="utf-8")
    return (
        text.replace("{componentName}", component)
        .replace("{figmaLink}", figma_link)
        .replace("{layersName}", layers)
        .replace("{packageName}", config.LIBRARY_PACKAGE)
        .replace("{docsPort}", str(config.DOCS_PORT))
    )
