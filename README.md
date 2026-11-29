# My Feather Repo

One Feather source that combines your own IPAs with apps pulled from existing sources.

- `config.json` – repo name and icon, plus the list of upstream sources to pull in
- `apps.json` – your own apps (edit by hand or with `add_ipa.py`)
- `source.json` – the generated file; this is the one you add to Feather
- `scripts/build.py` – merges everything into `source.json`
- `scripts/add_ipa.py` – reads an IPA and adds or updates it in `apps.json`

## Setup (one time)

1. Create a **public** GitHub repo and push this folder to it.
2. In `config.json`, set `name`, `identifier`, `iconURL`, and add your upstream sources.
3. On GitHub, create a release with the tag `ipas`. Your IPA files go there as assets
   (they don't go in the repo itself, because git files are capped at 100 MB).
4. Under Settings → Actions → General → Workflow permissions, choose "Read and write".
5. In Feather, go to Sources → add:
   `https://raw.githubusercontent.com/abimaelfrancot/feather-repo/refs/heads/main/source.json`
   (the `refs/heads/` form avoids a stale cached copy GitHub sometimes serves for the short `main/` URL)

## Adding existing repos

Add each source URL to `upstreams` in `config.json`:

```json
{ "url": "https://some.repo/source.json", "include": [], "exclude": ["com.unwanted.app"] }
```

- `include`: if it's non-empty, only those bundle IDs are pulled from that source
- `exclude`: those bundle IDs are skipped

If the same bundle ID shows up more than once, the winner is `apps.json`, then `githubReleases`, then upstreams in the order listed.

## Auto-tracking a GitHub repo's releases

Add the repo under `githubReleases` in `config.json`:

```json
{ "repo": "owner/name", "asset": "regex matching the .ipa filename", "name": "Display name", "maxVersions": 5 }
```

On every build the latest releases are checked. Only Info.plist and the icon are read from each IPA, using partial downloads,
so new versions show up within 6 hours without anything being stored in this repo.

## Adding your own IPA

1. Upload `MyApp.ipa` to the `ipas` release.
2. Run:

```bash
python3 scripts/add_ipa.py MyApp.ipa --developer "Me" --description "What it does" --icon "https://…/icon.png"
```

```bash
python3 scripts/build.py
```

3. Commit and push. Running `add_ipa.py` on a newer build of the same app adds the new version at the top.

GitHub Actions also rebuilds `source.json` every 6 hours, which keeps the upstream apps current.
If an upstream is down, its last good copy is used.

## Hosting on Netlify

`netlify.toml` is already set up. Netlify publishes only `source.json` and `icons/`, and redeploys on every push,
including the 6-hourly rebuild from GitHub Actions.

1. Sign in at app.netlify.com, then go to **Add new site → Import an existing project → GitHub** and pick `feather-repo`.
2. Leave the build settings as they are, since they come from `netlify.toml`, and click **Deploy**.
3. Optional: under Site configuration → **Change site name**, pick a name, e.g. `abimael-feather`.
4. In Feather, add `https://YOUR-SITE.netlify.app/source.json`.
