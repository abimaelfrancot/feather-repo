#!/usr/bin/env python3
"""Read an IPA's Info.plist and add/update it in apps.json.

Usage:
  python3 scripts/add_ipa.py MyApp.ipa [--url DOWNLOAD_URL] [--icon ICON_URL]
                             [--developer NAME] [--description TEXT] [--notes TEXT]

If --url is omitted, the URL is releaseBaseURL (from config.json) + the IPA's filename,
so upload the IPA to that GitHub release with the same filename.
"""
import argparse
import datetime
import json
import os
import sys
import urllib.parse
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ipa_utils import extract_icon, read_info as _read_info  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_info(ipa):
    with zipfile.ZipFile(ipa) as z:
        return _read_info(z), extract_icon(z)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ipa")
    p.add_argument("--url")
    p.add_argument("--icon")
    p.add_argument("--developer")
    p.add_argument("--description")
    p.add_argument("--notes", default="")
    args = p.parse_args()

    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    apps_path = os.path.join(ROOT, cfg.get("localApps", "apps.json"))
    with open(apps_path, encoding="utf-8") as f:
        data = json.load(f)

    info, icon_png = read_info(args.ipa)
    bid = info["CFBundleIdentifier"]
    name = info.get("CFBundleDisplayName") or info.get("CFBundleName") or bid
    version = info.get("CFBundleShortVersionString") or info.get("CFBundleVersion", "1.0")

    url = args.url
    if not url:
        base = cfg.get("releaseBaseURL", "")
        if not base or "YOUR_USER" in base:
            raise SystemExit("Pass --url, or set releaseBaseURL in config.json")
        url = base + urllib.parse.quote(os.path.basename(args.ipa))

    entry = {
        "version": version,
        "buildVersion": info.get("CFBundleVersion", ""),
        "date": datetime.date.today().isoformat(),
        "localizedDescription": args.notes,
        "downloadURL": url,
        "size": os.path.getsize(args.ipa),
        "minOSVersion": info.get("MinimumOSVersion", ""),
    }

    app = next((a for a in data["apps"] if a.get("bundleIdentifier") == bid), None)
    if app is None:
        app = {"name": name, "bundleIdentifier": bid, "developerName": "",
               "localizedDescription": "", "iconURL": "", "versions": []}
        data["apps"].append(app)
        action = "added"
    else:
        action = "updated"
    app["versions"] = [entry] + [v for v in app.get("versions", []) if v.get("version") != version]
    if args.icon is None and icon_png and cfg.get("rawBaseURL"):
        rel = f"icons/{bid}.png"
        os.makedirs(os.path.join(ROOT, "icons"), exist_ok=True)
        with open(os.path.join(ROOT, rel), "wb") as f:
            f.write(icon_png)
        args.icon = cfg["rawBaseURL"] + rel
        print(f"saved icon -> {rel}")
    for key, val in (("iconURL", args.icon), ("developerName", args.developer),
                     ("localizedDescription", args.description)):
        if val is not None:
            app[key] = val

    with open(apps_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"{action} {name} ({bid}) v{version} -> {url}")


if __name__ == "__main__":
    main()
