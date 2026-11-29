#!/usr/bin/env python3
"""Merge upstream sources + your own apps into one Feather/AltStore-format source.

Usage: python3 scripts/build.py [config.json]

Priority when the same bundle ID appears more than once:
  your apps.json  >  upstreams in the order listed in config.json
If an upstream can't be fetched, the last good copy in .cache/ is used.
"""
import hashlib
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, ".cache")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fetch(url):
    cache_file = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + ".json")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "feather-repo-builder/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8-sig"))
        os.makedirs(CACHE, exist_ok=True)
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return data
    except Exception as e:
        if os.path.exists(cache_file):
            print(f"  ! {url} failed ({e}); using cached copy", file=sys.stderr)
            return load_json(cache_file)
        print(f"  ! {url} failed ({e}); skipping", file=sys.stderr)
        return None


def normalize(app):
    """Make sure an app has both a `versions` list and the legacy top-level fields."""
    app = dict(app)
    versions = app.get("versions") or []
    if not versions and app.get("downloadURL"):
        versions = [{
            "version": app.get("version", "1.0"),
            "date": app.get("versionDate", ""),
            "localizedDescription": app.get("versionDescription", ""),
            "downloadURL": app["downloadURL"],
            "size": app.get("size", 0),
        }]
    versions = [v for v in versions if v.get("downloadURL")]
    if not versions or not app.get("bundleIdentifier"):
        return None
    app["versions"] = versions
    latest = versions[0]
    app["version"] = latest.get("version", "")
    app["versionDate"] = latest.get("date", "")
    app["versionDescription"] = latest.get("localizedDescription", "")
    app["downloadURL"] = latest["downloadURL"]
    app["size"] = latest.get("size", 0)
    app.setdefault("name", app["bundleIdentifier"])
    app.setdefault("developerName", "")
    app.setdefault("localizedDescription", "")
    app.setdefault("iconURL", "")
    return app


def main():
    config_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "config.json")
    cfg = load_json(config_path)
    merged = {}

    local_path = os.path.join(ROOT, cfg.get("localApps", "apps.json"))
    local = load_json(local_path).get("apps", []) if os.path.exists(local_path) else []
    for a in local:
        a = normalize(a)
        if a:
            merged[a["bundleIdentifier"]] = a
    print(f"local: {len(merged)} apps")

    for up in cfg.get("upstreams", []):
        url = up["url"]
        if "example.com" in url:
            continue
        data = fetch(url)
        if not data:
            continue
        include = set(up.get("include") or [])
        exclude = set(up.get("exclude") or [])
        added = 0
        for a in data.get("apps", []):
            a = normalize(a)
            if not a:
                continue
            bid = a["bundleIdentifier"]
            if (include and bid not in include) or bid in exclude or bid in merged:
                continue
            merged[bid] = a
            added += 1
        print(f"{url}: +{added} apps")

    source = {
        "name": cfg["name"],
        "identifier": cfg["identifier"],
        "subtitle": cfg.get("subtitle", ""),
        "description": cfg.get("description", ""),
        "iconURL": cfg.get("iconURL", ""),
        "website": cfg.get("website", ""),
        "tintColor": cfg.get("tintColor", ""),
        "apps": sorted(merged.values(), key=lambda a: a["name"].lower()),
        "news": [],
    }
    out = os.path.join(ROOT, cfg.get("output", "source.json"))
    with open(out, "w", encoding="utf-8") as f:
        json.dump(source, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {out} ({len(merged)} apps)")


if __name__ == "__main__":
    main()
