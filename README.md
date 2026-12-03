# nakanohinatadx.github.io

Static GitHub Pages site for Hinata, with a dashboard and feature pages for live-camera maps, GPS, Taiwan store capture/search/routing, a Shikoku trip plan, and a 2026 Banana Gourmet archive map.

## Development setup

Development now includes a second PC (new notebook). Set up GitHub SSH access separately on each PC: create a unique SSH key pair and add that PC's public key to the GitHub account. Keep the private key on its own PC.

Before editing on either PC, update the local `main` branch:

```bash
git switch main
git pull --ff-only origin main
```

The repository is [nakanohinatadx.github.io](https://github.com/nakanohinatadx/nakanohinatadx.github.io). Review `AGENTS.md` for project-specific development and verification guidance.

The Banana Gourmet feature is `08_banana_gourmetmap.html`; its local 2026 archive catalog is `dB/banana_gourmet_2026.json`. The catalog retains TBS episode sources and project labels. GSI address-search results are provisional coordinate candidates; they require verification before being treated as exact shop locations or OSM features.

Refresh the static catalog from the official TBS archive with:

```powershell
py -3 build_banana_gourmet_2026.py --geocode
```
