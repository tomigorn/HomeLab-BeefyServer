# HomeLab-BeefyServer
Everything that runs on beefy: Docker stacks under `Docker/`, server docs under `Server/`, scripts. The repo is public: no secrets, no mail addresses, no real names.

## Git commits
- `Project Name: short description`. The project is the folder or service changed, written as it is normally written: `Jellyfin: …`, `Movie-Downloads: …`, `Server: …` for the docs.

## Code
- Everything self-written is Rust by default (services, sidecars, scripts beyond a few lines of shell).

## Projects
- One folder per project under `Projects/`, named as normally written (PascalCase, `Portainer-Agent`). Any type: Docker stacks, scripts, docs.

## Docker projects (`Docker/`)
- Run Docker with `sudo docker …`; `buntu` is not in the `docker` group on purpose (see `Server/2-Setup-DockerAndPortainer.md`). The Portainer agent here is managed from fastpi.
- `COMPOSE_PROJECT_NAME` in `.env` is the folder name in lowercase.
- The sample files in `Docker/` are the template. Every project has these four files:
  - `docker-compose.yaml`: the sectioned layout with banner blocks for Services, Networks, Volumes and a `# NAME` banner above each service.
  - `.env.example`: identical to `.env` except secret values are blank. Same variables, order and comments. Starts with `COMPOSE_PROJECT_NAME=`.
  - `.env`: the real values, gitignored.
  - `.gitignore`: ignores `.env` and every sensitive file or folder, per the sample.
- Every container gets a fixed IP (`ipv4_address`) on every network it joins, never a dynamic one: on fastpi a dynamic app took Traefik's pinned IP at boot (outage 2026-11-24).
- Media containers share one `/srv/video` → `/data` mount so Radarr can hardlink; see `Docker/Movie-Downloads/README.md`.
- `Docker/MEDIA-STACK-TODO.md` is the open-items list for the media stack.
- A change friends see (Jellyfin, Requests, audiobooks, …) gets the friends' wiki too: What's new entry + detail page; the wiki lives on fastpi, rules in its `~/Projects/Docker/Wiki/README.md` "Rules", then its `build.sh`.

## Media automation
- Start Sonarr/Radarr searches one at a time and wait for each to finish (Sonarr runs 3 commands at once; a pile of searches blocks its download-client check for hours and causes duplicate grabs, 2026-12-16).

## Project review checklist
- `_global/checklist.md`, created with the first project that needs it. Columns: `Project | Reviewed | Deployed | Image / Tag Version | my update performed date | Tag`.
- A new project gets a row with `❌` in Reviewed and Deployed and the other columns empty. Never set a `✅` and never fill the version, date or tag columns on your own.
