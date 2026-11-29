#!/usr/bin/env python3
"""Merge your apps + GitHub-release-tracked apps + upstream sources into one Feather source.

Usage: python3 scripts/build.py [config.json]

Priority when the same bundle ID appears more than once:
  apps.json  >  githubReleases  >  upstreams (in the order listed)
If an upstream can't be fetched, the last good copy in .cache/ is used.
"""
import hashlib
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ipa_utils import UA, extract_icon, open_remote_ipa, read_info  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, ".cache")
META_CACHE = os.path.join(CACHE, "release-meta.json")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def http_json(url, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8-sig"))


def fetch(url):
    cache_file = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + ".json")
    try:
        data = http_json(url)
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


def clean(o):
    """Drop empty strings/None recursively: Feather fails on e.g. "iconURL": ""."""
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items() if v not in ("", None)}
    if isinstance(o, list):
        return [clean(v) for v in o if v not in ("", None)]
    return o


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ][\d:.]+(Z|[+-]\d{2}:?\d{2})?)?$")


def _valid_url(u):
    return isinstance(u, str) and re.match(r"^https?://\S+$", u) is not None


def _valid_date(d):
    return isinstance(d, (int, float)) or (isinstance(d, str) and (
        _DATE_RE.match(d.strip()) or re.fullmatch(r"\d+(\.\d+)?", d.strip())
        or re.match(r"^[A-Z][a-z]{2},? ", d.strip())))


def feather_problems(app):
    """Mirror the strict parts of Feather's AltSourceKit decoder (ASRepository.swift).
    Any problem here would make Feather reject the WHOLE source."""
    p = []
    if not _valid_url(app.get("iconURL")):
        p.append("iconURL missing/invalid (required by Feather)")
    for k in ("downloadURL",):
        if k in app and not _valid_url(app[k]):
            p.append(f"{k} invalid")
    for k in ("versionDate", "date"):
        if k in app and not _valid_date(app[k]):
            p.append(f"{k} unparseable: {app[k]!r}")
    if "screenshotURLs" in app and not all(_valid_url(u) for u in app["screenshotURLs"]):
        p.append("screenshotURLs contains an invalid URL")
    if "permissions" in app and not all(
            isinstance(x, dict) and isinstance(x.get("type"), str) and isinstance(x.get("usageDescription"), str)
            for x in app["permissions"]):
        p.append("permissions malformed")
    for v in app.get("versions", []):
        if not isinstance(v.get("version"), str):
            p.append("a version is missing its version string")
        if "downloadURL" in v and not _valid_url(v["downloadURL"]):
            p.append(f"version {v.get('version')} downloadURL invalid")
    return p


def tracked_app(spec, cfg, meta_cache):
    """Build an app entry from a GitHub repo's releases, picking the asset matching spec['asset']."""
    repo = spec["repo"]
    pattern = re.compile(spec.get("asset", r"\.ipa$"))
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    releases = http_json(f"https://api.github.com/repos/{repo}/releases?per_page=20", headers)

    versions, info, zf = [], None, None
    for rel in releases:
        if rel.get("draft") or (rel.get("prerelease") and not spec.get("prereleases")):
            continue
        asset = next((a for a in rel.get("assets", []) if pattern.search(a["name"])), None)
        if not asset:
            continue
        url = asset["browser_download_url"]
        meta = meta_cache.get(url)
        if meta is None:
            print(f"  reading {asset['name']} (partial download)")
            zf = open_remote_ipa(url)
            i = read_info(zf)
            meta = {k: i.get(k, "") for k in ("CFBundleIdentifier", "CFBundleDisplayName", "CFBundleName",
                                              "CFBundleShortVersionString", "CFBundleVersion",
                                              "MinimumOSVersion")}
            meta_cache[url] = meta
        if info is None:
            info = meta
        notes = (rel.get("body") or "").strip()
        versions.append({
            "version": meta["CFBundleShortVersionString"] or rel["tag_name"].lstrip("v"),
            "buildVersion": meta["CFBundleVersion"],
            "date": rel["published_at"][:10],
            "localizedDescription": f"{rel.get('name') or rel['tag_name']}\n\n{notes}".strip()[:4000],
            "downloadURL": url,
            "size": asset["size"],
            "minOSVersion": meta["MinimumOSVersion"],
        })
        if len(versions) >= spec.get("maxVersions", 5):
            break
    if not versions:
        print(f"  ! {repo}: no release asset matched {pattern.pattern}", file=sys.stderr)
        return None

    bid = spec.get("bundleIdentifier") or info["CFBundleIdentifier"]
    icon_url = spec.get("iconURL", "")
    if not icon_url and cfg.get("rawBaseURL"):
        rel_path = f"icons/{bid}.png"
        icon_path = os.path.join(ROOT, rel_path)
        if not os.path.exists(icon_path):
            zf = zf or open_remote_ipa(versions[0]["downloadURL"])
            png = extract_icon(zf)
            if png:
                os.makedirs(os.path.dirname(icon_path), exist_ok=True)
                with open(icon_path, "wb") as f:
                    f.write(png)
        if os.path.exists(icon_path):
            icon_url = cfg["rawBaseURL"] + rel_path
    return {
        "name": spec.get("name") or info["CFBundleDisplayName"] or info["CFBundleName"] or bid,
        "bundleIdentifier": bid,
        "developerName": spec.get("developerName", repo.split("/")[0]),
        "localizedDescription": spec.get("localizedDescription", f"Tracked from github.com/{repo}"),
        "iconURL": icon_url,
        "versions": versions,
    }


def main():
    config_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "config.json")
    cfg = load_json(config_path)
    merged = {}

    def add(app):
        app = normalize(app) if app else None
        if not app or app["bundleIdentifier"] in merged:
            return False
        app.pop("marketplaceID", None)  # Feather rejects AltStore PAL entries
        app = clean(app)
        problems = feather_problems(app)
        if problems:
            print(f"  ! dropping {app.get('name')} ({app['bundleIdentifier']}): {'; '.join(problems)}",
                  file=sys.stderr)
            return False
        merged[app["bundleIdentifier"]] = app
        return True

    local_path = os.path.join(ROOT, cfg.get("localApps", "apps.json"))
    local = load_json(local_path).get("apps", []) if os.path.exists(local_path) else []
    print(f"local: +{sum(add(a) for a in local)} apps")

    meta_cache = load_json(META_CACHE) if os.path.exists(META_CACHE) else {}
    for spec in cfg.get("githubReleases", []):
        try:
            ok = add(tracked_app(spec, cfg, meta_cache))
            print(f"github {spec['repo']}: {'+1 app' if ok else 'skipped'}")
        except Exception as e:
            print(f"  ! github {spec['repo']} failed ({e})", file=sys.stderr)
    os.makedirs(CACHE, exist_ok=True)
    with open(META_CACHE, "w", encoding="utf-8") as f:
        json.dump(meta_cache, f, indent=1)

    for up in cfg.get("upstreams", []):
        url = up["url"]
        data = fetch(url)
        if not data:
            continue
        include = set(up.get("include") or [])
        exclude = set(up.get("exclude") or [])
        added = sum(add(a) for a in data.get("apps", [])
                    if a.get("bundleIdentifier")
                    and not (include and a["bundleIdentifier"] not in include)
                    and a["bundleIdentifier"] not in exclude)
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
    source = clean(source)
    source["news"] = []
    for k in ("iconURL", "website", "headerURL"):
        if k in source and not _valid_url(source[k]):
            print(f"  ! removing invalid source {k}: {source.pop(k)!r}", file=sys.stderr)
    if not source["apps"]:
        sys.exit("no valid apps - not writing source.json (Feather rejects empty sources)")
    out =os.path.join(ROOT, cfg.get("output", "source.json"))
    with open(out, "w", encoding="utf-8") as f:
        json.dump(source, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {out} ({len(merged)} apps)")


if __name__ == "__main__":
    main()
