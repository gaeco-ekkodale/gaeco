# 1. Setting up an app

From nothing to an app that is registered, logs in to Kafka and runs locally. The rules behind each
step are in [contract, 2. Onboarding](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#2-onboarding); the
registration in full is in the PlatformConfig's
[App registration](https://github.com/gaeco-ekkodale/PlatformConfig/blob/main/docs/developer/06-app-registration.md).

## 1. Choose the name

Your app has one name, its repository name `app-<slug>`. The slug `<slug>` is lowercase letters and
digits, starting with a letter, parts joined by a single `-` (e.g. `raumbuch`, `excel-worker`). The
name is the package id in your `manifest.yaml`, the value of the label `app.client` of your services
and your Keycloak client id. Everything else follows from it:

| What | Value | Example |
|---|---|---|
| `packageId`, label `app.client`, Keycloak client | `app-<slug>` | `app-raumbuch` |
| Kafka principal | `User:app-<slug>` | `User:app-raumbuch` |
| Further Keycloak clients of the app | `app-<slug>-<part>` | `app-raumbuch-mcp` |
| Inbox | `ekkodale.gaeco.graph.inbox.app-<slug>` | `ekkodale.gaeco.graph.inbox.app-raumbuch` |
| Your own topics | `ekkodale.gaeco.app-<slug>.*` | `ekkodale.gaeco.app-raumbuch.exports` |
| Consumer groups | `app-<slug>.<purpose>` | `app-raumbuch.graph` |
| Transactional ids | `app-<slug>.<purpose>` | `app-raumbuch.import` |
| `ce_source` header | `app-<slug>` | `app-raumbuch` |
| Audiences of other servers | their client ids | `core-instance` |

- A value of `app.client` matches `^(core|app)-[a-z][a-z0-9]*(-[a-z0-9]+)*$`. The platform services
  follow the same rule with `core-`, e.g. `core-use-case` with the slug `use-case`. The `app.client`
  value of a registered app is a module; further clients get no module rights. Inbox, topics, message keys and
  sources use the full id `app-<slug>`, never the slug alone, so no app reaches the topics of a platform service.
- A slug belongs to one package and is unique across `core-` and `app-`. The AppRegistry reserves it
  for the package that publishes it first, and the PlatformConfig Server refuses a deploy of another
  package that uses it (409).
- The slugs of the platform services belong to their packages: `access`, `event-router`, `guideline`,
  `homepage`, `instance`, `ontology`, `platform-config`, `plugin-host` and `use-case`; the
  AppOrchestrator keeps its client `app-orchestrator`. `graph` and `debug` are reserved: no module may
  have them.

## 2. Register the app with labels

You do not create the Keycloak client, its roles, the inbox or the Kafka rights yourself, and you
enter no secret. Your compose file says what the app needs, with labels:

```yaml
services:
  raumbuch-server:
    expose:
      - 80
    environment:
      - KEYCLOAK_CLIENT_ID=app-raumbuch
      - KEYCLOAK_CLIENT_SECRET=${KEYCLOAK_CLIENT_SECRET}
    labels:
      - "app.client=app-raumbuch"             # the client app-raumbuch
      - "app.client.secret=${KEYCLOAK_CLIENT_SECRET}"
      - "app.client.kafka=true"
      - "app.client.inbox=true"               # only if it writes graph data
      - "app.client.role.admin=Darf Raumbücher verwalten"

  raumbuch-client:
    expose:
      - 80
    labels:
      app.client: "app-raumbuch"            # the same client: the plugin app-raumbuch/App
      app.client.audiences: "core-instance" # only if the plugin calls other app servers
      app.mfe.displayName: "Raumbuch"
      app.mfe.description: "Room books per building"
      app.mfe.route: "${MOUNT_ROUTE}"
      app.mfe.entrypointPath: "/assets/remoteEntry.js"
      app.mfe.exposedModule: "App"
      app.mfe.iconPath: "/raumbuch.svg"
```

| Label | Meaning |
|---|---|
| `app.client` | Required. The client id the service belongs to, `app-<slug>`. Several services may carry the same id (a server and its plugin). A service with an id of its own (e.g. a worker, `app-raumbuch-worker`) gets a client, rights and inbox of its own. |
| `app.client.secret` | Required on every backend service: the client's secret. Take it from a field of your env schema with `secret: true` and `generate: true`; the AppOrchestrator creates the value, the PlatformConfig Server sets it on the client. Backends of one client carry the same value; a plugin carries none. |
| `app.client.kafka` | `"true"`: the client gets Kafka access. |
| `app.client.inbox` | `"true"`: the client gets the inbox `ekkodale.gaeco.graph.inbox.app-<slug>`. Only for an app that writes graph data; needs `app.client.kafka`. |
| `app.client.role.<role>` | A client role your server checks; the value is its description. One label per role. Role names: lowercase letters, digits, `-`. |
| `app.client.audiences` | The other servers your plugin calls, as their client ids, comma-separated (e.g. `"core-instance,core-ontology"`). Its token then names their clients in `aud` and carries the user's roles of them. Needs a plugin of the client. |
| `app.mfe.*` | The service is a UI plugin, an app or a viewer. Both: `entrypointPath`, `exposedModule`. An app: `displayName`, `route`, optional `description`, `iconPath`. A viewer: `viewer.title` and `viewer.classifications` or `viewer.formats`, optional `viewer.indicator`, `viewer.keepMounted`, see [Viewers](07-viewers.md). |

- A service with `app.client` and without `app.mfe.*` is a **backend**. Your compose file gives it
  its client id and secret under the names your server reads; the client gets a service account.
- A service with `app.client` and `app.mfe.*` is a **plugin**: exactly one app (in the menu, at its
  route) or one viewer (next to an app). Its plugin id is `<client id>/<exposedModule>`, e.g.
  `app-raumbuch/App`; an app with a viewer runs two containers, gladly from the same image. It gets
  no secret. The shell loads it from its container name and its first exposed TCP port.
- Kafka, inbox, roles and audiences belong to the client: they may stand on any of its services, and
  the union counts.
- A plugin calls only its own backend unless it declares others: its token names `app-<slug>` in
  `aud` and carries only your roles, plus the servers in `app.client.audiences` and the user's roles
  of them. Any other server refuses the token. A declared app that is not installed is left out of
  the token.
- Every client with a plugin also gets the role `user` ("Darf das Plugin öffnen"). It is a platform
  role: do not declare it. The PlatformConfig Server gives the roles of such a client, `user` included, to the
  group `Admin`. No other group gets a role automatically.
- Invalid labels block the deploy before any container starts (400), e.g. a missing or malformed
  client id, an unknown `app.client.*` label, the role `user`, a flag other than `true`/`false`, an
  inbox without Kafka, or `app.client.audiences` without a plugin, with a malformed client id or with the
  client's own. Other `app.*` labels are ignored.

## 3. What the platform creates

When the AppOrchestrator deploys your package, it sends the labels and the files of your package's
folder `gaeco/` (see [7](#7-the-package-for-the-apporchestrator)) to the PlatformConfig Server before
`docker compose up`: the container of the environment with the label `orchestrator.platform=true`. Only
the PlatformConfig Server holds admin rights in Keycloak and Kafka. It creates or updates:

- the confidential Keycloak client `app-<slug>` with the secret from `app.client.secret`, with a
  service account for a backend and the client scope `kafka` with `app.client.kafka`;
- the declared roles, and `user` for a plugin;
- your Kafka ACLs, and with `app.client.inbox` your inbox (1 partition, `cleanup.policy=delete`,
  7 days retention);
- your ontologies and guidelines in the Ontology and Guideline Service, owned by your package.

A deploy is a transaction: prepare only adds and sets the client's secret, commit after a successful
start removes what the new version no longer declares, and abort after a failed start takes back
what prepare added, a replaced secret included. The secret is never stored by the PlatformConfig
Server. Details:
[App registration](https://github.com/gaeco-ekkodale/PlatformConfig/blob/main/docs/developer/06-app-registration.md),
[platform registration](https://github.com/gaeco-ekkodale/AppOrchestrator/blob/main/docs/user/01-stacks.md#platform-registration).

The PluginHost gets your plugins from the PlatformConfig Server and exchanges the user's token for one of
your client; it has no admin rights. The page **Apps** of the PlatformConfig shows what your package
declares and what Keycloak, Kafka and the services have, and repairs what is missing.

Your server reads its client id and secret at start and fails when either is missing. The id
`app-<slug>` is fixed in your compose file, the secret is a generated field of your env schema.

## 4. What you may do on the broker

Nothing is allowed without an ACL. The table is in
[contract, 2](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#2-onboarding). In practice:

- **Write** only into your inbox. You cannot create it or change its settings.
- **Own** `ekkodale.gaeco.app-<slug>.*`: create, write and configure topics there, e.g. for data you
  publish for others.
- **Read** every `ekkodale.gaeco.*` topic and its settings: the state topics, the service topics and
  the topics of other apps.
- **Use** consumer groups and transactional ids that start with `app-<slug>.`.

You cannot write any other topic, create topics outside your prefix, or use a group or transactional
id of another app.

## 5. The Kafka login

The broker accepts only SASL/OAUTHBEARER with an access token of your client's service account. Use
the OIDC client credentials grant with the scope `kafka`. The broker checks the audience `kafka`,
which this scope adds, and takes your principal from the `client_id` claim. A user's token does not
get in.

In every client built on librdkafka (confluent-kafka for Python, .NET, Go, C/C++, JavaScript):

| Setting | Value |
|---|---|
| `bootstrap.servers` | from `KAFKA_ADDRESS` |
| `security.protocol` | `SASL_PLAINTEXT`, or `SASL_SSL` where the operator's listener uses TLS |
| `sasl.mechanism` | `OAUTHBEARER` |
| `sasl.oauthbearer.method` | `oidc` |
| `sasl.oauthbearer.client.id` | `KEYCLOAK_CLIENT_ID` (`app-<slug>`) |
| `sasl.oauthbearer.client.secret` | `KEYCLOAK_CLIENT_SECRET` |
| `sasl.oauthbearer.token.endpoint.url` | `<keycloak>/realms/<realm>/protocol/openid-connect/token` |
| `sasl.oauthbearer.scope` | `kafka` |

- The client fetches and renews the token itself. The broker makes every connection log in again
  within an hour, so a disabled client loses access.
- The client may exist only shortly after your service started (see [local development](#8-local-development)).
  Keep requesting the token until it works; librdkafka's OIDC login retries by itself.
- The Java client has the same values under its own names (KIP-768, `OAuthBearerLoginCallbackHandler`).

## 6. Configuration

| Variable | Meaning | Where it comes from |
|---|---|---|
| `KAFKA_ADDRESS` | Bootstrap address | Shared variable of the environment. Locally `gaeco-broker:29092` in Docker, `localhost:9092` from the host. |
| `KEYCLOAK_CLIENT_ID` | `app-<slug>` | Fixed in your compose file. |
| `KEYCLOAK_CLIENT_SECRET` | Its secret | A generated field of your env schema; locally from `.env`, see [8](#8-local-development). |
| `KEYCLOAK_URL`, `KEYCLOAK_SERVER_HOSTNAME`, `KEYCLOAK_REALM` | Keycloak inside the Docker network, its public host (the issuer) and the realm | Shared variables of the environment. |

- Build the token endpoint in your compose file from the Keycloak inside the Docker network:
  `${KEYCLOAK_URL}/realms/${KEYCLOAK_REALM}/protocol/openid-connect/token`. The .NET services pass
  it as `Kafka__TokenEndpoint` and the address as `Kafka__Address`.
- Consumer groups, transactional ids, topic names and client tuning are fixed in code, not
  configuration.

## 7. The package for the AppOrchestrator

An app ships as a package in an App Registry. The AppOrchestrator deploys it as a stack and asks for
its environment in a form. A package is a flat ZIP with:

| File | What |
|---|---|
| `manifest.yaml` | `packageId`, `version`, `name`, `description`, `dockerComposeFile`, `envSchemaFile`, `iconFile`, `readmeFile`, `tags`, `isPrivate`, `packageFiles`. |
| `docker-compose.yml` | The services with the labels of [2](#2-register-the-app-with-labels), on the environment network. |
| `.env.schema.yaml` | The variables the deploy form asks for, e.g. `KAFKA_ADDRESS`, a database password or the client secret. |
| icon, `README.md` | Shown in the App Store. |
| `gaeco/` | Optional: your ontologies (`*.ttl`) and guidelines (`*.guideline`), see below. |

**The compose file:**

- Join the environment network, which the AppOrchestrator names:

  ```yaml
  networks:
    gaeco-network:
      name: ${ENVIRONMENT_NETWORK}
      external: true
  ```

  The broker, Keycloak, the PluginHost and the PlatformConfig Server are there. Locally it is
  `gaeco-local`.
- Bind mounts start with `${VOLUME_BASE_PATH}` or `${PACKAGE_FILES_DIR}`.
- The AppOrchestrator sets `STACK_NAME`, `ENVIRONMENT_NETWORK`, `TRAEFIK_NETWORK`,
  `VOLUME_BASE_PATH` and `PACKAGE_FILES_DIR`. Every other variable the file uses must be in the env
  schema.
- Values of your own package stand fixed in the file: database names and users, the client id,
  `Production`, your host names derived from `${DOMAIN}` (e.g. `raumbuch.api.${DOMAIN}`).
- The route of your plugin is a field of your env schema with a default (e.g. `MOUNT_ROUTE`,
  default `/raumbuch`), so it can be changed when another app uses the same route.
- What concerns the environment or other services is a shared variable of the environment, set once
  on the environment in the AppOrchestrator: `DOMAIN`, `IMAGE_BASE_PATH`, `KAFKA_ADDRESS`,
  `KEYCLOAK_URL`, `KEYCLOAK_SERVER_HOSTNAME`, `KEYCLOAK_REALM`, `S3_*`, `OTLP_ENDPOINT`,
  `PLUGINHOST_CLIENT_HOSTNAME`, the host names and URLs of the platform services. Your
  schema lists them as required fields with the same definition as the other packages. Values that
  are the same in every environment have a default: the addresses inside the Docker network
  (`KAFKA_ADDRESS` `gaeco-broker:29092`, `KEYCLOAK_URL` `http://keycloak-server:8080`, `S3_ADDRESS`,
  `OTLP_ENDPOINT`, `*_SERVER_URL`), `KEYCLOAK_REALM` `gaeco`, `IMAGE_BASE_PATH` and the client ids
  of the platform. `DOMAIN`, the public host names and secrets have none; a group holding such a
  field must not be `advanced`.
- No `${VAR:-default}` in the file: a value is fixed or comes from the schema.
- Write the image tag into the package's compose file. The gaeco builds replace `${…_TAG}` in
  `image:` with the build version when they pack.

**The env schema** has `groups` and `envSchema`. A field has `name`, `label`, `type` (`text`,
`number`, `boolean`, `url`, `hostname`, `select`), and optionally `description`, `required`,
`default`, `secret`, `generate` (the AppOrchestrator creates the value on the first install and keeps
it), `group` and `advanced` (expert view only):

```yaml
groups:
  - id: platform
    label: Platform services
    advanced: true
  - id: database
    label: Database
    advanced: true

envSchema:
  - name: KAFKA_ADDRESS
    label: Kafka address
    description: "Bootstrap address (host:port) of the Kafka broker on the environment network."
    type: text
    required: true
    group: platform

  - name: KEYCLOAK_CLIENT_SECRET
    label: Keycloak client secret
    description: "Secret of the service's Keycloak client; the platform host sets it on the client."
    type: text
    secret: true
    required: true
    generate: true
    group: keycloak

  - name: RAUMBUCH_POSTGRES_PASSWORD
    label: PostgreSQL password
    type: text
    secret: true
    required: true
    generate: true
    group: database
```

**The models** your app brings go into the folder `gaeco/` of the package, only `*.ttl` (ontologies)
and `*.guideline` (guidelines), each declared under `packageFiles` in the manifest:

```yaml
packageFiles:
  - name: gaeco/mont-raumbuch.ttl
  - name: gaeco/mont-raumbuch.guideline
```

- They belong to your package: their owner in the Ontology and Guideline Service is the package id.
  The PlatformConfig Server checks them with the prepare (a model that cannot be uploaded, or one of
  another owner, blocks the deploy before any container starts), uploads them with the commit, and
  archives them when the package is uninstalled; an admin may delete an archived model.
- `mont` is the platform's own model and comes with the PlatformConfig Server. Bring only your
  extension (`mont-<name>`), never `mont` itself.
- The base models (IFC 4.3, IBPDI, Brick, gaeco links such as `links:BuildingHasIfcBuilding`) are
  the [model packages](../../../README.md#model-packages) of this repository, uploaded before the
  first import; do not copy them into `gaeco/`. Without the ontology of a predicate the event
  router refuses every relation with it.
- Your app writes data of a classification only once its guideline is published; a seed script loads
  test data at most, no guidelines or ontologies.
- Locally, without a package, upload your model once in the PlatformConfig, or install your package
  locally through the AppOrchestrator.

How stacks are deployed, updated and removed:
[AppOrchestrator, Managing stacks](https://github.com/gaeco-ekkodale/AppOrchestrator/blob/main/docs/user/01-stacks.md).
The [`_docker`](https://github.com/gaeco-ekkodale/app-boilerplate/tree/main/_docker) folder of
app-boilerplate is a complete package of a backend with an inbox, an app and a viewer.

## 8. Local development

Start the platform first ([quick start](../../../README.md#quick-start)). Locally the PlatformConfig Server runs in **local
mode**: it creates the clients that the containers of the environment network declare and that
Keycloak lacks, with the secret in their label `app.client.secret`. So your app needs no entry in the
realm export and no install through the AppOrchestrator.

1. Keep your local deltas in a `docker-compose.override.yml` next to `docker-compose.yml`: fixed
   published ports (`127.0.0.1:5080:80`), `http://` addresses, `Development`, `build:` sections.
2. In `.env` (with a committed `.env.example`): the system values (`ENVIRONMENT_NETWORK=gaeco-local`,
   …), the shared variables with their local values (`DOMAIN=localhost`,
   `KAFKA_ADDRESS=gaeco-broker:29092`, `KEYCLOAK_URL=http://keycloak-server:8080`, …) and a dev
   secret of your choice in `KEYCLOAK_CLIENT_SECRET`.
3. `docker compose up`; Compose merges `docker-compose.override.yml` by itself.

The AppOrchestrator sends the PlatformConfig Server a snapshot of the network after every container
start. It then creates your client, roles, ACLs and inbox and passes your plugin on to the PluginHost,
and it appears in the shell's app menu. Your backend's first login attempts may fail until then.

From the IDE, use the same client id and dev secret (a .NET server: top-level keys in
`Server/Api/appsettings.Development.json`), the broker `localhost:9092` and the token endpoint
`http://localhost:9345/realms/gaeco/protocol/openid-connect/token`. The client exists once a labelled
container of your app has been started; it stays in Keycloak.

### Demo data of an app

An app can bring demo data that builds on the core demo of this repository
([demo data](../../../README.md#demo-data)). It lives in the app repository:

```
_docker/demo/
  seed.py            runs once per call
  requirements.txt   optional, installed with pip first (e.g. confluent-kafka~=2.16.0 for Kafka)
  ...                anything else the seed reads (JSON, files to upload)
```

**Who runs it.** `start.bat demo` in the app repository, after the core seed. Without `_docker/demo/seed.py` the app has no demo data
(`start.bat demo` says so and exits 0). The seed runs in `python:3.12-slim` on the network
`gaeco-local`: `_docker/demo` is mounted read-only at `/demo` (the working directory), the helper
`gaeco_demo` ([`demodata/lib`](../../../demodata/lib/) of this repository) at `/demo-lib` on
`PYTHONPATH`. Services are reached by their compose names, e.g. `http://instance-server`.
`GAECO_EXT_DIR` points to the clone of this repository when it is not next to the app repository.

**Environment.** The app's `_docker/.env`, then the stack's values (they win over the same names):

| Variable | Value |
|---|---|
| `KEYCLOAK_BACKEND_URL`, `KEYCLOAK_REALM` | Keycloak as containers reach it |
| `KAFKA_ADDRESS`, `KAFKA_TOKEN_ENDPOINT` | the broker and its token endpoint |
| `KEYCLOAK_PLUGINHOST_CLIENT_CLIENT_ID`, `KEYCLOAK_PLUGINHOST_SERVER_CLIENT_ID`, `KEYCLOAK_PLUGINHOST_SERVER_CLIENT_SECRET` | the admin login and its token exchange |
| `DEMO_ADMIN_USER`, `DEMO_ADMIN_PASSWORD` | a user of the group `Admin` (default `admin`) |
| `DEMO_USE_CASE` | the demo use case (default `Demo`) |

The Kafka functions log in as `KEYCLOAK_CLIENT_ID` with `KEYCLOAK_CLIENT_SECRET` (from the app's
`.env`). Most apps' `.env` has no `KEYCLOAK_CLIENT_ID`; set it in the seed before the first Kafka call:
`os.environ.setdefault("KEYCLOAK_CLIENT_ID", "app-<slug>")`.

**Preconditions.** The core seed has run: the use case `Demo` exists and is assigned to every app
client with Kafka access (yours included, once your app has started), the group `Admin` may read and
write the demo graph, and the graph holds the building `ekkodale Headquarter` (IBPDI `Building`) with
the IFC model `Buero_Friedrichstrasse_gaeco_2.ifc` attached by the IFC Importer, if it runs. Your app
is running.

**Rules.**

- Idempotent: a second run changes nothing. Look before you create; derive node ids from names
  (`uuid5`); a `Snapshot` batch states the complete state of its source.
- Every wait is bounded: `wait_until` gives up after `DEMO_WAIT_SECONDS` (600 by default).
- Exit code 0 means done; anything else means failed. `raise SystemExit("ERROR: ...")` ends with 1 and
  the message.

**The helper `gaeco_demo`** (standard library; the Kafka functions import `confluent_kafka` when
called). The admin token needs an audience per service it calls: `core-use-case`, `core-access`,
`core-platform-config`, `core-instance`, or your own `app-<slug>`.

| Function | What |
|---|---|
| `Admin(audiences).get()` | access token of the admin user with these audiences |
| `use_case_id(admin, name=None, timeout=None)` | id of the use case (default `DEMO_USE_CASE`), waits for it |
| `find_use_case(admin, name=None)` | the use case `{id, name, ...}` or `None` |
| `admin_group_id(admin, group=None, timeout=None)` | id of the group `Admin` in the Access Service, waits for it |
| `import_rights(admin, use_case, rights_file, group=None)` | imports a rights file (format `gaeco.access-rights`, as `demodata/seed/demo-accessrights.json`), mode Merge, only if rights are missing; waits until the Access Service knows the properties |
| `assign_use_case(admin, client_id, use_case, current=None)` | adds the use case to a client's use cases, keeps the others |
| `find_node(admin, use_case, name, classification=None, timeout=None)` | the node with this name (classification: IRI, last part or name), waits until the Instance Service has it |
| `find_nodes(admin, use_case, text, take=100)` | nodes whose name contains `text` (Instance Service `GET /{useCaseId}/Instances/graph/search`) |
| `call(method, url, token=None, body=None, form=None, timeout=60)` | HTTP with JSON: `(status, answer)` |
| `send_files(method, url, files, token=None, timeout=900)` | multipart upload of `[(field, Path)]` |
| `wait_until(what, attempt, timeout=None, fatal=True, interval=5)` | repeats `attempt()` until it returns a value; `("wait", reason)` means not yet |
| `wait_for_http(what, url, timeout=None)` | waits until `GET url` answers 200 |
| `log(text)`, `require(*names)` | a log line; ends the seed if variables are missing |
| `create_producer()`, `send_batch(producer, use_case, source, nodes, relations, mode="Snapshot")` | one batch into your inbox in one transaction, with the CloudEvents headers; returns the `BatchId` |
| `state_topic_end(use_case)`, `wait_for_batch(use_case, batch_id, start, timeout=120)` | the router's `BatchApplied` of the batch, or `None` |
| `wait_for_rights(use_case, needed)` | waits until the use case may write every `(classification, property)` |

```python
import os
os.environ.setdefault("KEYCLOAK_CLIENT_ID", "app-example")
import gaeco_demo as g

admin = g.Admin(["core-use-case", "core-instance", "app-example"])
use_case = g.use_case_id(admin)
building = g.find_node(admin, use_case, "ekkodale Headquarter", "Building")
g.wait_for_http("the Example server", "http://example-server/health")
# look up what exists in the app, create only what is missing ...
g.log(f"Demo data of Example in '{g.USE_CASE}' for {building['name']}.")
```

## 9. Check it

1. A plugin appears in the shell's app menu for members of `Admin`.
2. Keycloak (<http://localhost:9345/admin> locally, realm `gaeco`) has the client `app-<slug>` with a
   service account, the optional scope `kafka` and your roles.
3. With `app.client.inbox`, the broker has the topic `ekkodale.gaeco.graph.inbox.app-<slug>`.
4. Your backend logs in. `SASL authentication failed` means a wrong secret or token endpoint;
   `TOPIC_AUTHORIZATION_FAILED` means a topic outside your rights, or rights not yet granted.

Next: [writing graph data](02-writing-graph-data.md).
