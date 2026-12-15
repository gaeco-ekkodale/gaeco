# gaeco-ext — Orientation & Maintenance

This documentation supplements the [README](../../README.md). The README answers **"How do I
start the whole thing?"**. This document answers **"What is this, how does it fit
together, and where do I do what?"** — intended for everyone who maintains this repo
or wants to understand it.

---

## 1. What this repo is (and what it isn't)

`gaeco-ext` is the **welcome / customer repo** for gaeco. Goal:

> Start the entire gaeco platform locally with **a single command** — without
> building source code, using exclusively **prebuilt public
> container images**.

| This repo (`gaeco-ext`)                                       | A service repository (e.g. `AccessService`)          |
|---------------------------------------------------------------|------------------------------------------------------|
| Operations only: Compose files, `.env`, model packages, demo data | Source code and documentation of exactly one service |
| Pulls finished images from a registry                         | Is where that service's image comes from             |
| Audience: customers, demos, quick local stack                 | Audience: development on that service                |
| Nothing to build                                              | A local toolchain is needed to build it              |

The published service repositories contain the source and its documentation. The internal release
tooling is **not** part of them — images are consumed here by tag, and how they came to be is not
this repo's concern.

**gaeco is not one codebase.** Every service is its own repository, developed, versioned and
released independently; this repo only composes the resulting images. That is the reason a
version bump here is a single `*_TAG` in `.env` rather than a coordinated release — and the
reason there is no single checkout that contains "all of gaeco".

Anyone who wants to work **on the source code** of a service belongs in that service's own
repository. The [README](../../README.md#source-code) links all of them.

Each service repository carries its own documentation in its README and `docs/`: `docs/user/` describes
using the module, `docs/developer/` working on it. This repo documents the running of the
platform — the [user guide](../user/README.md) for using it, this document for maintaining the
deployment — and building apps for it: the [developer guide](modules/README.md).

---

## 2. The fastest start (short version)

**Windows:** double-click `start-gaeco.bat` (macOS/Linux: `./start-gaeco.sh`) → prompts for clean
start + demo data, starts (images only), opens the browser.

**Manual:**
```bash
cp .env.example .env          # 1. Create configuration
docker compose up -d          # 2. Start the stack
```

→ Open the platform: **http://localhost:5000** (Plugin Host), login `admin` / `admin`.

The full guide including credentials is in the [README](../../README.md).
Load demo data: [`demodata/setup-demo-data.md`](../../demodata/setup-demo-data.md).

---

## 3. How the stack fits together

```
                         Browser  →  http://localhost:5000
                                         │
                                 ┌───────────────┐   tokens per plugin   ┌──────────┐
                                 │  Plugin Host  │ ─────────────────────▶│ Keycloak │
                                 └───────┬───────┘   clients, roles,     └──────────┘
                                         │           Kafka ACLs, inboxes
                       labels of every   │
                       container         │
                                 ┌───────────────┐
                                 │ App Orchestr. │  watches the network gaeco-local
                                 └───────────────┘

  writes                                                                 reads
  Instance ──▶ ekkodale.gaeco.graph.inbox.instance ──┐              ┌──▶ ekkodale.gaeco.graph.public.<useCaseId>.current
  demodata ──▶ ekkodale.gaeco.graph.inbox.demodata ──┼▶ Event Router┤    (one state topic per use case)
  <app>    ──▶ ekkodale.gaeco.graph.inbox.<app>    ──┘      ▲       └──▶ ...
                                                            │ model, rights, use cases
  Guideline, Ontology, Access, UseCase ──▶ ekkodale.gaeco.{guideline,ontology,access,usecase}.public.*

  Infrastructure: Kafka (Keycloak login), S3 (SeaweedFS), Aspire — general-services.yml, keycloak.yml
```

- **One graph.** Modules write what they know into their own inbox; the Event Router checks it
  against the rights of the use case and writes the result into the state topic of every use case
  that may read it. Instance shows and edits that graph.
- **Kafka needs a login.** Every service logs in with its Keycloak client (SASL/OAUTHBEARER,
  scope `kafka`); the broker allows only what the ACLs of that client allow.
- **Registration by labels.** A container with `app.client: <name>` is the app `<name>`. The App
  Orchestrator sends the labels of every container in `gaeco-local` to the PlatformConfig Server, which
  creates the client `app-<name>`, its roles, its Kafka ACLs and with `app.client.inbox` its inbox. The
  platform's own clients are in the realm export; any other client the PlatformConfig Server creates
  locally with the secret of the backend's label `app.client.secret` (the apps here use
  `PLATFORMCONFIG_LOCAL_CLIENT_SECRET`).

**Startup order** (controlled via `depends_on`): Keycloak → Kafka, S3 → platform services →
Plugin Host and clients → App Orchestrator.

**Network:** All containers are on the shared network `gaeco-local` and reach each other by
service name (e.g. `gaeco-broker`, `keycloak-server`). Each service additionally has its own
internal network for its database; SeaweedFS and the Kafka admin listener sit on internal networks
of their own.

---

## 4. Overview of the services

| Service            | Compose file                 | Purpose                                                    | UI port | API port |
|--------------------|------------------------------|------------------------------------------------------------|---------|----------|
| **Plugin Host**    | `pluginhost.yml`             | Shell / main entry point; shows the plugins                | 5000    | 5240     |
| **App Orchestrator** | `apporchestrator.yml`      | Installs packages; sends the container labels to the PlatformConfig Server | 3000 | 6241 |
| **Event Router**   | `eventrouter.yml`            | Applies the inboxes to the one graph, state topic per use case | 5261 | 5260     |
| **Ontology**       | `ontology-service.yml`       | Ontologies (Turtle): classes and relations                 | –       | 5023     |
| **Guideline**      | `guideline-service.yml`      | Guidelines: classifications and properties                 | –       | 5008     |
| **UseCase**        | `usecase-service.yml`        | Use cases (managed in PlatformConfig)                      | –       | 5130     |
| **Access**         | `access-service.yml`         | Rights per use case, user group and property               | 3132    | 5131     |
| **Instance**       | `instance-service.yml`       | Graph and table views of a use case, editing (ArcadeDB); properties viewer in the host's bar | 5026 | 5024 |
| **PlatformConfig** | `platformconfig-service.yml` | Registers the apps from their labels; manage guidelines and ontologies | 3133 | 5134 |
| **Homepage**       | `homepage-service.yml`       | Start page with the setup checklist (client only)          | 3136    | –        |
| Infrastructure     | `general-services.yml`       | Kafka, Kafka UI, S3 (SeaweedFS), Aspire monitoring         | see below |        |
| Keycloak           | `keycloak.yml`               | Identity provider (+ realm import)                         | 9345    |          |

**Infrastructure UIs:** Keycloak Admin `:9345/admin` · Kafka UI `:8080` (read only) ·
S3 console `:23646` · Aspire monitoring `:18888`. Kafka for apps on the host: `localhost:9092`.

> All ports are defaults, bound to `127.0.0.1`, and can be changed in `.env` (block 2).

That table is what ships here, not what the platform can consist of. A module is registered from
the labels on its containers, so adding one — ours, yours, or a third party's — is a new
`<service>.yml` and an `include:` line, not a change to the shell. See
[Extensions](../../README.md#extensions).

---

## 5. Structure of the repo

```
gaeco-ext/
├── start-gaeco.bat / .sh       # interactive start (clean start + demo data, images only)
├── docker-compose.yml          # entry point: includes all service composes via include:
├── .env.example                # ALL configuration values  (copy → .env)
├── .env                        # your local configuration (do not commit!)
├── docker-compose-files/       # one compose per service
│   ├── general-services.yml    #   Kafka, S3 (SeaweedFS), Kafka UI, Aspire
│   ├── keycloak.yml            #   identity provider + realm import
│   ├── <service>.yml           #   per platform service (+ MFE client)
│   ├── demodata.yml            #   demo data loader (profile demodata)
│   └── apps/                   #   one compose per app, all included (comment out in docker-compose.yml)
├── keycloak/
│   ├── gaeco-realm.json        #   realm gaeco: platform clients, roles, admin user
│   └── orchestrator-realm.json #   realm orchestrator: the App Orchestrator's login
├── demodata/
│   ├── load-demo-data.py       #   the loader (runs in the container demodata-loader)
│   ├── setup-demo-data.md      #   guide for it
│   ├── models/                 #   standard models: guidelines and ontologies, one folder per model
│   ├── apps/                   #   the apps' models, one folder per packageId
│   ├── seed/                   #   demo graph + access rights import file
│   ├── IFC/models/             #   IFC demo models (Medical Clinic; others internal)
│   └── excel/                  #   demo spreadsheet + mapping for the Excel Importer
├── docs/                       # this documentation, user guide, developer guide
└── volumes/                    # all persistent data (created at startup)
```

The structure of a service compose file is always the same (example `access-service.yml`):
a **`<service>-postgres`** (DB, its own internal network), a **`<service>-server`**
(backend image with `app.client`, attached to `gaeco-network`, logs in with
`KEYCLOAK_CLIENT_ID`/`KEYCLOAK_CLIENT_SECRET`) and — if present — a **`<service>-client`**
(Microfrontend, carrying `app.client` and the `app.mfe.*` labels).

---

## 6. Where do I do what?  (Task → location)

| I want to …                                       | … then here                                                                 |
|---------------------------------------------------|-----------------------------------------------------------------------------|
| **Start (interactive)**                           | `start-gaeco.bat` / `start-gaeco.sh` — prompts for clean start + demo data  |
| **Bump image version(s)**                         | `.env` → block 1 (`*_TAG`, e.g. `ACCESS_SERVER_TAG=1.4.0`)                   |
| **Set registry / org**                            | `.env` → `IMAGE_REGISTRY`                                                    |
| **Change a port** (collision)                     | `.env` → block 2                                                            |
| **Change passwords / secrets**                    | `.env` → block 3; client secrets in block 4 must match `keycloak/gaeco-realm.json` |
| **Add a user**                                    | Keycloak admin console — [user guide](../user/01-first-start.md#adding-a-user) |
| **Load a standard model (IBPDI, Brick, IFC)**     | `demodata/models/<model>/` → upload in Platform Config ([user guide](../user/02-data-model.md)) |
| **Leave out a service entirely**                  | `docker-compose.yml` → comment out the relevant `include:` line            |
| **Change env var / image of a service**           | the respective file in `docker-compose-files/<service>.yml`                |
| **Add a module / service**                        | create a new `<service>.yml` with `app.client` labels + add it under `include:` in `docker-compose.yml` + add ports/values in `.env.example` |
| **Build your own app**                            | [developer guide](modules/README.md), template [app-boilerplate](https://github.com/gaeco-ekkodale/app-boilerplate) |
| **Load demo data**                                | `docker compose --profile demodata run --rm demodata-loader` (see `demodata/setup-demo-data.md`) |
| **Change demo data**                              | `demodata/seed/demo-instances.json` (and the rights file if new properties are used) |
| **Where does persistent data go?**                | `volumes/` (path = `.env` → `VOLUME_BASE_PATH`)                            |
| **See logs of a service**                         | `docker compose logs -f <service>`                                          |
| **Reset everything (delete data)**                | start script → *Clean start? Y* — or `docker compose down -v` **plus** deleting `volumes/` |

> **Rule of thumb:** Values you change in day-to-day work (versions, ports, secrets)
> **always live in `.env`** — never in the Compose files. The Compose files
> describe the *structure* of a service, `.env` provides the *values*.

---

## 7. Typical tasks

**Update the version of a service**
```bash
# 1. set the tag in .env, e.g.  ACCESS_SERVER_TAG=1.4.0
docker compose pull access-server     # pull the new image
docker compose up -d access-server    # recreate the container
```

**Set up the stack cleanly from scratch**
```bash
docker compose down -v                # stop, remove the named volumes
rm -rf volumes                        # the actual data lives here — this is the reset
docker compose up -d                  # start fresh
```

Then load the demo data again ([`demodata/setup-demo-data.md`](../../demodata/setup-demo-data.md)).
The second line is not optional. `VOLUME_BASE_PATH` bind-mounts every database, Kafka, S3 and
Keycloak out to `volumes/` on the host, so `down -v` changes nothing about the data. The start
scripts do both when asked for a clean start.

**Check what's running**
```bash
docker compose ps
docker compose logs -f pluginhost-server
```

---

## 8. Identity and module registration

Two things are worth knowing about, because they explain most of what can look broken after a
first start. Neither needs configuring.

**Identity is preconfigured.** `keycloak/gaeco-realm.json` is imported on startup and contains the
platform clients with fixed local secrets, their roles and the `admin` user, so there is no
identity setup step. `keycloak/orchestrator-realm.json` adds the realm `orchestrator`, with which
the App Orchestrator logs in to the Plugin Host. Keycloak imports a realm only while it does not
exist yet; a changed realm file therefore needs a clean start. The only routine task is adding an
account — and the group it joins matters, because access rights are granted to groups: see
[Adding a user](../user/01-first-start.md#adding-a-user).

**Modules register themselves.** The containers carry `app.client` labels (see e.g.
`access-service.yml`); the **App Orchestrator** sends them to the PlatformConfig Server after every
container start, and it creates what they declare: the Keycloak client, its roles, the Kafka ACLs,
the inbox, the plugin in the shell. Members of the group `Admin` get every plugin. A shell with no
modules in it after a successful login, or a service that logs `SASL authentication failed` or
`TOPIC_AUTHORIZATION_FAILED`, is nearly always that step, so
`docker compose logs -f apporchestrator-server platformconfig-server` is where to look. The same
mechanism is what makes the platform extensible — a new module is a container with those labels.

> The passwords/secrets in `.env.example` are **local development values** — replace
> them before any non-local use.
