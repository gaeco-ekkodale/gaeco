<div align="center">
  <img src="https://raw.githubusercontent.com/gaeco-ekkodale/.github/main/assets/gaeco_logo_horizontal_color.png" width="200" alt="gaeco logo">

  # <repo-name>

  <em>Runs the complete gaeco platform locally with a single command — public container images only, no source build.</em>

  [![License](https://img.shields.io/badge/license-fair--code-blue.svg)](LICENSE.md)
  [![Version](https://img.shields.io/github/v/release/gaeco-ekkodale/gaeco)](../../releases)

  [gaeco-ekkodale Organization](https://github.com/gaeco-ekkodale) · [All Repos](https://github.com/orgs/gaeco-ekkodale/repositories)
</div>

---

gaeco (Graphs for Architecture, Engineering, Construction, Operations) is an event-driven microservice platform for BIM data management. It translates external building-industry standards (IFC, IBPDI, Brick Schema, ASHRAE 223 and others) into a shared, versioned classification and relationship model (Guideline + Ontology) and exposes consistent, graph-based building data (Instance) across use cases and departments — without forcing every consumer onto one rigid schema. Built for organizations managing building/portfolio data across disconnected departmental systems (construction, facilities management, leasing, accounting) that need automatic, reliable data propagation instead of manual, error-prone hand-offs.

> This project is licensed under the [Source Available](LICENSE.md). Source code is viewable and usable; commercial use is restricted.

---

Each service lives in a repository of its own — see [Source code](#source-code). This repo contains
no source code, only what is needed to run the platform.

> **Just started it and wondering what to do?** The [user guide](docs/user/README.md) takes an
> empty platform through its setup and on to creating data — data model, UseCase, permissions down to
> the single property, then the graph and table views.
>
> **More than just starting it?** How the services fit together and **where you change what**
> is described in [`docs/developer/orientation.md`](docs/developer/orientation.md).
>
> **Build your own app?** The [developer guide](docs/developer/modules/README.md) takes you from an
> empty repository to an app in the shell that reads and writes the graph; the template
> [app-boilerplate](https://github.com/gaeco-ekkodale/app-boilerplate) implements it.

---

## Prerequisites

- **Docker** + **Docker Compose v2** (Docker Desktop on Windows/Mac is sufficient)
- **[Git LFS](https://git-lfs.com/)** — the `.guideline` files of the model packages are stored via LFS;
  without it a clone yields ~130 byte pointer files instead of the real data. Install it
  **before** cloning, or run `git lfs pull` afterwards.

  ```bash
  # Windows (winget)
  winget install -e --id GitHub.GitLFS

  # macOS (Homebrew)
  brew install git-lfs

  # Debian/Ubuntu
  sudo apt install git-lfs

  # after installing, once per machine
  git lfs install
  ```

  After cloning, verify LFS actually resolved the files instead of leaving pointer stubs —
  `demodata/models/ibpdi/IBPDI.guideline` should be about 1.4 MB; if it is ~130 bytes, LFS
  did not run and you need to install it and run `git lfs pull`.

- ~8 GB of free RAM for the full stack
- About 24 free Docker networks: Docker Desktop has about 30 by default. If the start fails with
  "all predefined address pools have been fully subnetted", remove unused networks
  (`docker network prune`) or leave apps out in `docker-compose.yml`.
- Free ports (defaults, changeable in `.env`): see the table below

---

## Quick start

Clone this repository first (Git LFS must be installed beforehand, see [Prerequisites](#prerequisites)),
then `cd` into it before continuing below.

### Windows (recommended): a single double-click

Run `start-gaeco.bat`. The script asks interactively:

1. **Clean start?** – stop the stack and delete all volumes/data (for a fresh state).
2. **With demo data?** – runs the demo data loader after startup (see [Demo data](#demo-data)).
   Either way it uploads the [model packages](#model-packages) first.

After that it pulls the images, starts the stack (**images only, no build**), waits
until everything is healthy, and opens http://localhost:5000. On macOS and Linux,
`start-gaeco.sh` does the same. On the very first run it creates
`.env` from the template, which already ships with a working `IMAGE_REGISTRY` — no
configuration needed unless you want to pull from your own registry instead.

### Manual (all platforms)

```bash
# 1. Create configuration (IMAGE_REGISTRY already comes pre-filled and usable;
#    only change it in .env if you want to pull from a different registry)
cp .env.example .env

# 2. Start the stack
docker compose up -d

# 3. Follow the logs (optional)
docker compose logs -f pluginhost-client
```

The first start takes a while (images are pulled, databases initialized,
Keycloak realm imported). After that:

**→ Open the platform: [http://localhost:5000](http://localhost:5000)** (Plugin Host)

Log in as **`admin`** / **`admin`**. The realm is imported ready to use, so there is no identity
setup to do first; adding further accounts is described in
[the user guide](docs/user/01-first-start.md#adding-a-user).

> **Upgrading from a stack before the event router?** Its data does not carry over (PostgreSQL 18,
> new topics, new realm): stop it and start clean (`start-gaeco.bat` → *Clean start? Y*, or
> `docker compose down` and delete `volumes/`).

---

## Accessing the services

| Service | URL | Credentials (default) |
|---|---|---|
| **Plugin Host (main entry point)** | http://localhost:5000 | Keycloak login |
| Keycloak Admin | http://localhost:9345/admin | `admin` / `admin` |
| App Orchestrator | http://localhost:3000 | none (local only) |
| Kafka UI (read only) | http://localhost:8080 | `gaeco` / `gaeco` |
| S3 console (SeaweedFS) | http://localhost:23646 | `gaecoadmin` / `gaecoadmin` |
| S3 API | http://localhost:8333 | `S3_ACCESS_KEY` / `S3_SECRET_KEY` |
| Aspire Monitoring | http://localhost:18888 | Token from `ASPIRE_TOKEN` |

The API servers of the individual services are located at `localhost:5xxx` (see `.env`, block 2).
All ports are bound to `127.0.0.1`. Kafka listens on `localhost:9092`; it accepts only the login of
a Keycloak client (SASL/OAUTHBEARER).

---

## Extensions

gaeco is **modular**. What you see after logging in is not one application but a shell with modules
loaded into it — and that list is open. A module can come from us, from you, or from a third party:
anything that brings a microfrontend and declares itself can take its place beside the ones shipped
here, whether it extends an existing capability or adds a new one.

A module declares itself with labels on its containers: `app.client: <name>` is its identity, and
`app.client.kafka`, `app.client.inbox`, `app.client.role.*` and `app.mfe.*` say what it needs. The
App Orchestrator watches the containers of the network `gaeco-local` and sends their labels to the
PlatformConfig Server, which creates the module's Keycloak client, its Kafka rights and its inbox
`ekkodale.gaeco.graph.inbox.<name>`, and has the Plugin Host show its plugin. Locally the PlatformConfig
Server creates the client with the secret of the backend's label `app.client.secret`; the apps here use
`PLATFORMCONFIG_LOCAL_CLIENT_SECRET` from `.env`. So adding a module is a
deployment step rather than a rebuild of the platform. How to build one: the
[developer guide](docs/developer/modules/README.md).

### Standard models

The guidelines and ontologies of IBPDI, Brick, IFC 4.3 and the links between them are in
[`demodata/models/`](demodata/models/), one folder per model; the models of the apps in
[`demodata/apps/`](demodata/apps/), one folder per app. `start-gaeco.bat` / `start-gaeco.sh`
upload both on every start (the demo seed's model step); by hand:

```bash
docker compose --profile demodata run --rm demodata-loader python -u seed.py models
```

On any other installation an admin uploads the `.ttl` and `.guideline` files of all four packages
once, before the first import, in the plugin **Platform Config**, view **Data Model**. Without their
ontologies the event router refuses every relation (and the whole batch with it).

---

## Source code

gaeco is not one codebase. Every service is developed, versioned and released on its own, and
this repo only composes the resulting images — which is why a version bump here is a single
`*_TAG` in [`.env`](.env.example) rather than a coordinated release.

The repositories below are the source. Where the *images* come from is a separate setting —
`IMAGE_REGISTRY` in `.env` — and need not be the same organisation.

| Service | What it does | Repository |
| --- | --- | --- |
| Plugin Host | The shell all modules are loaded into; owns login and navigation | [PluginHost](https://github.com/gaeco-ekkodale/PluginHost) |
| App Orchestrator | Installs packages and registers the containers with the shell | [AppOrchestrator](https://github.com/gaeco-ekkodale/AppOrchestrator) |
| Event Router | Keeps the one graph: applies what the modules write into their inboxes | [core-event-router](https://github.com/gaeco-ekkodale/core-event-router) |
| Homepage | Start page and setup checklist | [Homepage](https://github.com/gaeco-ekkodale/Homepage) |
| Platform Config | Upload and manage guideline and ontology | [PlatformConfig](https://github.com/gaeco-ekkodale/PlatformConfig) |
| Guideline Service | Stores the classifications and their properties | [GuidelineService](https://github.com/gaeco-ekkodale/Guideline-Service) |
| Ontology Service | Stores the permitted relationships | [OntologyService](https://github.com/gaeco-ekkodale/Ontology-Service) |
| UseCase Service | The working contexts | [UseCaseService](https://github.com/gaeco-ekkodale/UseCase-Service) |
| Access Service | Permissions per property, per user group, per UseCase | [AccessService](https://github.com/gaeco-ekkodale/Access-Service) |
| Instance Service | The graph and table views of the data, and editing it | [InstanceService](https://github.com/gaeco-ekkodale/Instance-Service) |

The guideline files that the platform runs on are produced by the Guideline Editor, not written by
hand; it is not published.

Each repository carries its own documentation: the README, `docs/user/` for using the module and
`docs/developer/` for working on it.

---

## Demo data

The [`demodata/`](demodata/) folder holds a small demo graph (portfolio, buildings, floors, spaces)
and a seed that uploads the models, sets up the use case `Demo` and three use cases that show the
same building with other rights, and writes the graph into its inbox like any module. With the IFC
Importer running it also imports the IFC models of a Medical Clinic (architecture and HVAC), and
of the ekkodale Headquarter where its internal model is there.

```bash
docker compose --profile demodata run --rm demodata-loader
```

Details in [`demodata/setup-demo-data.md`](demodata/setup-demo-data.md).

---

## Stopping & cleaning up

```bash
docker compose down            # stop the stack, keep all data
docker compose down -v         # stop the stack and remove its named volumes
rm -rf volumes                 # ... and this is what actually deletes the data
```

`down -v` on its own is **not** a reset. The databases, Kafka, S3 and Keycloak are bind-mounted from
`volumes/` (path from `VOLUME_BASE_PATH` in `.env`) — a folder on your disk, not a Docker volume — so
the stack comes back up with everything still in it. Deleting that folder is the step that empties
the platform, and `start-gaeco.bat` does both when you answer **Y** to *Clean start?*.

---

## Structure of this repo

```
gaeco/
├── start-gaeco.bat / .sh       # interactive start (clean start + demo data)
├── docker-compose.yml          # includes all service composes via include:
├── .env.example                # all configuration values (copy -> .env)
├── docker-compose-files/       # one compose per service
│   ├── general-services.yml    #   Kafka, S3 (SeaweedFS), Kafka UI, Aspire
│   ├── keycloak.yml            #   identity provider + realm import
│   ├── eventrouter.yml         #   event router (the graph)
│   ├── <service>.yml           #   one per platform service (+ Microfrontend client)
│   ├── pluginhost.yml          #   shell and app registration
│   ├── apporchestrator.yml     #   packages and container snapshots
│   ├── demodata.yml            #   demo data loader (profile demodata)
│   └── apps/                   #   one compose per app, all included by default
├── keycloak/                   # realms gaeco (clients, roles, admin user) and orchestrator
├── demodata/                   # standard models, demo graph, rights file, loader, IFC models, Excel
└── docs/                       # orientation, user guide, developer guide
```

---

## If the modules do not appear after login

The clients (Access, Instance, PlatformConfig, …) carry `app.client` and `app.mfe.*` labels. The **App
Orchestrator** sends them to the PlatformConfig Server, which registers the plugins and creates the
clients and Kafka rights. An empty shell after a successful login, or a service that logs
`SASL authentication failed`, is almost always that registration, so these logs are the place to look:

```bash
docker compose logs -f apporchestrator-server platformconfig-server
```

Passwords/secrets in `.env.example` are **local development values** — replace them before any
non-local use.
