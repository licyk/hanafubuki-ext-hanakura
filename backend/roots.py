"""Map supported instance types and their component directories into Hanakura model roots."""

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from hanakura import ModelRoot

SUPPORTED = {"builtin:comfyui": "trackComfyUI", "builtin:sd-webui": "trackSdWebUI"}


def supported_groups(instances: Iterable[dict[str, Any]]) -> set[str]:
    """The management entry remains usable even with no tracked folders."""
    return {
        instance["id"]
        for instance in instances
        if instance.get("type") in SUPPORTED
        and instance.get("availability", {}).get("state") == "available"
        and instance.get("lifecycle", {}).get("state") != "deleting"
    }


def model_roots(instances: Iterable[dict[str, Any]], settings: dict[str, Any]) -> list[ModelRoot]:
    """The host remains the source of instance identity; never write into its directories."""
    if not settings.get("autoTrack", True):
        return []
    roots: list[ModelRoot] = []
    for instance in instances:
        family = instance.get("type")
        if family not in SUPPORTED or not settings.get(SUPPORTED[family], True):
            continue
        if instance.get("lifecycle", {}).get("state") != "ready":
            continue
        if instance.get("availability", {}).get("state") != "available":
            continue
        core_path = instance.get("components", {}).get("core", {}).get("path")
        if not core_path:
            continue
        core = Path(core_path)
        if not core.is_absolute():
            continue
        group, name = instance["id"], instance["name"]
        models = core / "models"
        if models.is_dir():
            layout = "comfyui" if family == "builtin:comfyui" else "sd-webui"
            roots.append(ModelRoot(models, layout=layout, name=name, id=f"{group}:models", group=group))
        embeddings = core / "embeddings"
        if family == "builtin:sd-webui" and embeddings.is_dir():
            roots.append(
                ModelRoot(
                    embeddings,
                    name=f"{name} / embeddings",
                    id=f"{group}:embeddings",
                    kind="embedding",
                    group=group,
                )
            )
    return roots
