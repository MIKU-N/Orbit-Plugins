#!/usr/bin/env python3
"""Validate Orbit community plugins, build deterministic zip packages, and update registry.json."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import os
import pathlib
import re
import sys
import urllib.parse
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGINS_DIR = ROOT / "plugins"
DIST_DIR = ROOT / "dist"
REGISTRY_PATH = ROOT / "registry.json"

VALID_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*\.[a-z0-9][a-z0-9.-]*$")
VALID_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
PLACEHOLDER_RE = re.compile(r"\{\{[^{}]+\}\}")

MAX_SINGLE_FILE_BYTES = 5 * 1024 * 1024
MAX_ZIP_BYTES = 10 * 1024 * 1024
SKIP_FILES = {".DS_Store", "Thumbs.db", ".gitkeep", "market.json"}
VALID_CATEGORIES = {"life", "tools", "monitor", "media", "productivity", "other"}
FIXED_ZIP_TIME = (2025, 1, 1, 0, 0, 0)


def fail(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def extract_proxy_hosts(http_proxy: dict) -> list[str]:
    hosts: set[str] = set()
    if not isinstance(http_proxy, dict):
        return []
    for rule in http_proxy.values():
        if not isinstance(rule, dict):
            continue
        raw_url = str(rule.get("url") or "").strip()
        if not raw_url:
            continue
        if raw_url.startswith("{{"):
            hosts.add("*")
            continue
        cleaned = PLACEHOLDER_RE.sub("placeholder", raw_url)
        parsed = urllib.parse.urlparse(cleaned)
        if parsed.hostname and parsed.hostname != "placeholder":
            hosts.add(parsed.hostname.lower())
        else:
            hosts.add("*")
    return sorted(hosts)


def build_deterministic_zip(plugin_dir: pathlib.Path) -> bytes:
    buf = io.BytesIO()
    files: list[pathlib.Path] = []
    for p in sorted(plugin_dir.rglob("*")):
        if p.is_dir():
            continue
        if p.is_symlink():
            fail(f"{plugin_dir.name}: symlinks are not allowed ({p.relative_to(plugin_dir)})")
        rel = p.relative_to(plugin_dir)
        if any(part in SKIP_FILES or part.startswith(".") for part in rel.parts):
            continue
        size = p.stat().st_size
        if size > MAX_SINGLE_FILE_BYTES:
            fail(f"{plugin_dir.name}: file {rel} exceeds 5 MB limit ({size} bytes)")
        files.append(p)

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in files:
            arcname = p.relative_to(plugin_dir).as_posix()
            info = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, p.read_bytes())

    data = buf.getvalue()
    if len(data) > MAX_ZIP_BYTES:
        fail(f"{plugin_dir.name}: packaged zip exceeds 10 MB limit ({len(data)} bytes)")
    return data


def load_existing_registry() -> dict:
    if not REGISTRY_PATH.exists():
        return {}
    try:
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Orbit Plugins marketplace registry")
    parser.add_argument("--check", action="store_true", help="Validate plugins without writing dist/ or registry.json")
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", "MIKU-N/Orbit-Plugins"),
        help="GitHub repository slug (owner/repo)",
    )
    parser.add_argument(
        "--branch",
        default=os.environ.get("GITHUB_REF_NAME", "main") or "main",
        help="Default branch name for homepage links",
    )
    args = parser.parse_args()

    if not PLUGINS_DIR.is_dir():
        fail(f"plugins directory not found: {PLUGINS_DIR}")

    existing_reg = load_existing_registry()
    existing_by_id = {
        item.get("id"): item
        for item in existing_reg.get("plugins", [])
        if isinstance(item, dict) and item.get("id")
    }

    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entries: list[dict] = []
    expected_zips: dict[str, bytes] = {}
    seen_ids: set[str] = set()

    for plugin_dir in sorted(p for p in PLUGINS_DIR.iterdir() if p.is_dir() and not p.name.startswith(".")):
        manifest_path = plugin_dir / "manifest.json"
        if not manifest_path.is_file():
            fail(f"{plugin_dir.name}: missing manifest.json")

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail(f"{plugin_dir.name}: invalid manifest.json ({exc})")

        if not isinstance(manifest, dict):
            fail(f"{plugin_dir.name}: manifest.json must be a JSON object")

        plugin_id = str(manifest.get("id") or "").strip().lower()
        if not plugin_id or len(plugin_id) < 3 or len(plugin_id) > 64 or ".." in plugin_id or not VALID_PLUGIN_ID_RE.match(plugin_id):
            fail(f"{plugin_dir.name}: invalid plugin id '{plugin_id}' (expected lowercase <namespace>.<name>)")
        if plugin_id.startswith("orbit."):
            fail(f"{plugin_dir.name}: plugin id cannot use reserved 'orbit.' prefix")
        if plugin_id != plugin_dir.name:
            fail(f"{plugin_dir.name}: directory name must match manifest.id '{plugin_id}'")
        if plugin_id in seen_ids:
            fail(f"duplicate plugin id: {plugin_id}")
        seen_ids.add(plugin_id)

        name = str(manifest.get("name") or "").strip()
        if not name:
            fail(f"{plugin_id}: manifest.name is required")

        version = str(manifest.get("version") or "").strip()
        if not VALID_SEMVER_RE.match(version):
            fail(f"{plugin_id}: manifest.version '{version}' must be valid semver (e.g. 1.0.0)")

        external = manifest.get("external")
        if not isinstance(external, dict):
            fail(f"{plugin_id}: manifest.external is required for community plugins")

        entry_file = str(external.get("entry") or "widget.html").strip().lstrip("/")
        if not entry_file or ".." in entry_file:
            fail(f"{plugin_id}: invalid external.entry '{entry_file}'")
        if not (plugin_dir / entry_file).is_file():
            fail(f"{plugin_id}: external.entry '{entry_file}' does not exist")

        render_mode = str(external.get("renderMode") or "").strip().lower()
        if not render_mode:
            render_mode = "esm" if entry_file.lower().endswith((".mjs", ".js")) else "iframe"
        if render_mode not in {"iframe", "esm"}:
            fail(f"{plugin_id}: invalid external.renderMode '{render_mode}'")

        market_meta: dict = {}
        market_path = plugin_dir / "market.json"
        if market_path.is_file():
            try:
                market_meta = json.loads(market_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                fail(f"{plugin_id}: invalid market.json ({exc})")

        def pick(key: str, default=None):
            if key in market_meta and market_meta[key] not in (None, ""):
                return market_meta[key]
            if key in manifest and manifest[key] not in (None, ""):
                return manifest[key]
            return default

        category = str(pick("category", "other")).strip().lower()
        if category not in VALID_CATEGORIES:
            category = "other"

        raw_tags = pick("tags", [])
        tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []

        access = manifest.get("access") if isinstance(manifest.get("access"), dict) else {}
        raw_perms = access.get("permissions") if isinstance(access.get("permissions"), list) else []
        permissions = sorted({str(p).strip() for p in raw_perms if str(p).strip()})

        config_fields = external.get("configFields") if isinstance(external.get("configFields"), list) else []
        has_secret_fields = any(
            isinstance(f, dict) and (bool(f.get("secret")) or str(f.get("type") or "").lower() == "password")
            for f in config_fields
        )
        proxy_hosts = extract_proxy_hosts(external.get("httpProxy") or {})

        zip_bytes = build_deterministic_zip(plugin_dir)
        sha256_hex = hashlib.sha256(zip_bytes).hexdigest()
        zip_name = f"{plugin_id}-{version}.zip"
        download_path = f"dist/{zip_name}"
        expected_zips[zip_name] = zip_bytes

        homepage = str(
            pick("homepage", f"https://github.com/{args.repo}/tree/{args.branch}/plugins/{plugin_id}")
        ).strip()

        entry = {
            "id": plugin_id,
            "name": name,
            "version": version,
            "description": str(pick("description", "")).strip(),
            "author": str(pick("author", "Community")).strip(),
            "icon": str(pick("icon", "plug")).strip(),
            "category": category,
            "tags": tags,
            "minOrbitVersion": str(pick("minOrbitVersion", "")).strip(),
            "renderMode": render_mode,
            "permissions": permissions,
            "proxyHosts": proxy_hosts,
            "hasConfigFields": len(config_fields) > 0,
            "hasSecretFields": has_secret_fields,
            "downloadPath": download_path,
            "sha256": sha256_hex,
            "sizeBytes": len(zip_bytes),
            "homepage": homepage,
            "updatedAt": now_iso,
        }

        prev = existing_by_id.get(plugin_id)
        if prev:
            prev_cmp = {k: v for k, v in prev.items() if k != "updatedAt"}
            curr_cmp = {k: v for k, v in entry.items() if k != "updatedAt"}
            if prev_cmp == curr_cmp and prev.get("updatedAt"):
                entry["updatedAt"] = prev["updatedAt"]

        entries.append(entry)
        print(f"OK  {plugin_id}@{version} ({len(zip_bytes)} bytes, sha256={sha256_hex[:12]}...)")

    entries.sort(key=lambda item: item["id"])

    reg_updated_at = now_iso
    if existing_reg.get("plugins") == entries and existing_reg.get("updatedAt"):
        reg_updated_at = existing_reg["updatedAt"]

    registry = {
        "schemaVersion": 1,
        "name": existing_reg.get("name") or "Orbit 社区插件市场",
        "description": existing_reg.get("description") or "Orbit 官方维护的社区扩展插件源，支持在组件中心一键安装与更新。",
        "repo": args.repo,
        "updatedAt": reg_updated_at,
        "plugins": entries,
    }

    if args.check:
        print(f"Check passed: {len(entries)} plugin(s) validated.")
        return

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    for old_zip in DIST_DIR.glob("*.zip"):
        if old_zip.name not in expected_zips:
            old_zip.unlink()
    for zip_name, zip_bytes in expected_zips.items():
        target = DIST_DIR / zip_name
        if not target.exists() or target.read_bytes() != zip_bytes:
            target.write_bytes(zip_bytes)

    REGISTRY_PATH.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Registry updated: {REGISTRY_PATH} ({len(entries)} plugin(s))")


if __name__ == "__main__":
    main()
