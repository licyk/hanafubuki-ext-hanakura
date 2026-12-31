"""Translate the v2 WebUiInstanceSnapshot into the stable tracking projection."""

from typing import Any


def project_instances(snapshots: Any) -> list[dict[str, Any]]:
    if not isinstance(snapshots, list):
        raise TypeError("Invalid instance snapshot")
    projected = []
    for snapshot in snapshots:
        instance = snapshot["instance"]
        install = snapshot["install"]
        availability = snapshot["availability"]
        components = instance.get("componentPaths") or {}
        if not isinstance(instance["id"], str) or not isinstance(instance["name"], str):
            raise TypeError("Invalid instance identity")
        if not isinstance(components, dict) or not isinstance(availability, dict):
            raise TypeError("Invalid instance metadata")
        projected.append(
            {
                "id": instance["id"],
                "name": instance["name"],
                "type": install["type"],
                "lifecycle": install["lifecycle"],
                "availability": availability,
                "components": components,
            }
        )
    return projected
