import hashlib
import json
import zipfile
from pathlib import Path

import jsonschema
import pytest
from package import build
from release import release_tag, verify_assets

ROOT = Path(__file__).resolve().parents[1]


def test_update_feed_and_native_v2_package(tmp_path):
    archive = build(tmp_path)
    feed = tmp_path / "latest.json"
    (entry,) = json.loads(feed.read_text(encoding="utf-8"))
    with zipfile.ZipFile(archive) as bundle:
        manifest = json.loads(bundle.read("extension.json"))
        names = set(bundle.namelist())
        assert {
            "extension.json",
            "dist/index.js",
            "dist/style.css",
            "backend/main.py",
            "backend/host_auth.py",
            "backend/media_cookie.py",
        } <= names
        assert not any(n.startswith(("ui/", "schemas/", "web/", "tests/")) for n in names)
        assert not any("__pycache__" in n or n.endswith(".zip") for n in names)
        assert "hanafubuki-extension.toml" not in names
        assert b"hanafubuki-extension" not in bundle.read("requirements.txt")
        assert b"hanakura==0.1.11" in bundle.read("requirements.txt")
        assert b"__hanafubukiRuntime" in bundle.read("dist/index.js")
    schema = ROOT / "web/node_modules/@hanafubuki/extension-sdk/schemas/extension.schema.json"
    jsonschema.validate(manifest, json.loads(schema.read_text(encoding="utf-8")))
    assert manifest["engines"]["hanafubuki"] == ">=0.5.5"
    assert manifest["update"]["url"].endswith(f"/{feed.name}")
    assert entry["version"] == manifest["version"]
    assert entry["download_url"].endswith(f"/v{entry['version']}/{archive.name}")
    assert entry["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert release_tag(expected="v0.2.1") == verify_assets(tmp_path, expected="v0.2.1")


def test_release_assets_are_isolated_from_frontend_build(tmp_path):
    release = tmp_path / "release-assets"
    archive = build(release)
    assert {path.name for path in release.iterdir()} == {archive.name, "latest.json"}
    assert verify_assets(release) == release_tag()

    # The frontend build directory contains extra files; the release verifier must
    # continue rejecting a mixed directory rather than silently accepting it.
    (release / "index.js").write_text("// unrelated frontend artifact", encoding="utf-8")
    with pytest.raises(ValueError, match="exactly the ZIP and latest.json"):
        verify_assets(release)
