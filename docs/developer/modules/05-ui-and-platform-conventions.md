# 5. UI and platform conventions

What every gaeco app does the same way, so that the platform looks and behaves as one. The
references are the PluginHost, the AccessService and the InstanceService.

## The plugin in the shell

- The PluginHost loads your plugin with Module Federation: the `remoteEntry.js` and the exposed
  module from your `app.mfe.*` labels, see [setting up](01-setting-up-an-app.md#2-register-the-app-with-labels).
  It renders the module as a React component inside its own tree.
- Share `react`, `react-dom`, `react-router-dom` and `react-oidc-context` as singletons, as the host
  does. Your plugin then uses the host's router and auth context. Reference: InstanceService
  [`Client/vite.config.ts`](https://github.com/gaeco-ekkodale/Instance-Service/blob/main/Client/vite.config.ts) (`@module-federation/vite`).
- The browser logs in once, at the shell. For your plugin, the PluginHost exchanges the user's token
  for one of your client `app-<slug>` and provides it through `react-oidc-context`: read it with
  `useAuth()`. It renews the token with the shell session. Your plugin does not know its client id.
- Your roles are in `resource_access.app-<slug>.roles` of that token: `user` for everyone who may
  open the plugin, and the roles you declare with `app.client.role.<role>`. The group `Admin` has
  them all; other groups and users get them in Keycloak. Any user with `user` of your client sees
  and opens the plugin; no role of the PluginHost is needed.
- Your server validates the token against the realm, requires its own client `app-<slug>` in `aud`
  and checks those roles.
- A plugin calls only its own backend unless it declares others. The token names `app-<slug>` and
  carries only your roles; for each server your plugin also calls, add its client id to the label
  `app.client.audiences` (e.g. `"core-instance,core-ontology"`), and the token names that client too
  and carries the user's roles of it. See [setting up](01-setting-up-an-app.md#2-register-the-app-with-labels).
  Details and standalone development: [Keycloak clients per app](../keycloak/own-keycloak-client.md).
- The host passes the prop `showSnackbar(message, severity, options)` for short notices, and the
  shared selection with `select`, `FileViewer` and `showFile`, see [Viewers](07-viewers.md#the-props).

## Host colours

The PluginHost sets the platform colours as CSS variables on `:root`:

| Variable | Default |
|---|---|
| `--app-color-primary` | `#0d0599` |
| `--app-color-secondary` | `#98cdfa` |
| `--app-color-light` | `#f5f7f9` |

- **Use them; define no primary colours of your own.** With Tailwind, map them in `@theme` and use
  `bg-primary`, `text-primary`, `bg-primary/10`:

  ```css
  @theme {
  	--color-primary: var(--app-color-primary);
  	--color-secondary: var(--app-color-secondary);
  	--color-light: var(--app-color-light);
  }
  ```

- With MUI, read the variables at run time, with the host default as fallback, because MUI needs a
  concrete value to derive shades:
  `getComputedStyle(document.documentElement).getPropertyValue('--app-color-primary').trim() || '#0d0599'`.
- **Never define the `--app-color-*` variables on `:root` in your app.** That would override the
  host for every app.
- Neutral greys and status colours (error, warning, success) may be fixed.

Reference: PluginHost [`Client/src/index.css`](https://github.com/gaeco-ekkodale/PluginHost/blob/main/Client/src/index.css) and
[`Client/src/theme.ts`](https://github.com/gaeco-ekkodale/PluginHost/blob/main/Client/src/theme.ts); AccessService
[`Client/src/index.css`](https://github.com/gaeco-ekkodale/Access-Service/blob/main/Client/src/index.css) and
[`Client/src/styles/muiThemes.ts`](https://github.com/gaeco-ekkodale/Access-Service/blob/main/Client/src/styles/muiThemes.ts).

## Progress: hub and snackbar

A user who starts an upload or import must see that something happens. Every app with a backend
reports its own progress the same way.

**The server** has a SignalR hub at `/hubs/progress`:

- Event `ProgressChanged` with an array, one entry per stream: `source` (a stable name, e.g.
  `guidelines`), `pending`, `applied`, `subjectId` (what it works on, if anything), `retrying` and
  `rereading`. A service may add fields for its own streams.
- It sends the current state to a client when it connects, and then whenever it changed, at most
  every 500 ms. It sends on change, not on a timer: each progress source raises an event (the
  packages: `Changed` on their progress object), which wakes the sender.
- It needs no login: it carries only counts and ids. The client gets names from your authenticated
  API.

**What the numbers mean:**

| Stream | `pending` | `applied` | Snackbar line |
|---|---|---|---|
| A projection you read (guidelines, use cases, a state topic, ...) | end offset − saved position, 0 when caught up | the saved position (a Kafka offset) | "Reading guidelines", with a bar counted from where the catch-up began |
| A rebuild of a projection (`rereading`) | as above | as above | "Reading all guidelines again" |
| Your own outgoing work you count (e.g. events of an import being sent) | what is left | what is done | "Sending …", **done / total** with a bar |

The packages give you `Pending`, `Position` and `Rebuilding` per topic for the first two rows.

**The client** connects to the hub of its own backend only (WebSockets, no credentials) and shows a
snackbar:

- A line appears only after an activity ran for 1 s, so a single change does not flash.
- A finished line stays for 4 s, an error until it is dismissed.
- Once a stream is through, the client reloads the queries that show its data.
- It shows only the progress of its own backend, never the router's or other apps' data.

Reference: AccessService [`Server/Api/Hubs/ProgressHub.cs`](https://github.com/gaeco-ekkodale/Access-Service/blob/main/Server/Api/Hubs/ProgressHub.cs),
[`Server/Api/Services/ProgressBroadcastWorker.cs`](https://github.com/gaeco-ekkodale/Access-Service/blob/main/Server/Api/Services/ProgressBroadcastWorker.cs)
and [`Client/src/features/ConsumptionProgress/`](https://github.com/gaeco-ekkodale/Access-Service/tree/main/Client/src/features/ConsumptionProgress),
with [`Client/src/features/progress/progressBoard.ts`](https://github.com/gaeco-ekkodale/Access-Service/blob/main/Client/src/features/progress/progressBoard.ts),
which is the same file in every gaeco client with a snackbar; copy it unchanged. The Excel-Importer
shows the outgoing case.

## Logging

- Log the state of the Kafka connection, not each librdkafka event. Give every consumer, producer
  and admin client a log handler and an error handler. Log once at `Warning` when all brokers are
  unreachable, once at `Information` when the broker answers again; reconnect attempts at `Debug`.
  Fatal errors always at `Error`; login and ACL errors at `Error` and other errors at `Warning`,
  each once until its message changes.
- librdkafka writes durations and addresses into its messages; compare messages without digits, or
  the same error floods the log.
- Report recovery only on an answer of the broker (a message, the end of a partition, a delivery, a
  successful admin call); there is no timer.
- Reference: `KafkaConnectionLog` in AccessService
  [`Server/Api/Producer/`](https://github.com/gaeco-ekkodale/Access-Service/blob/main/Server/Api/Producer/KafkaConnectionLog.cs) and InstanceService
  [`Server/Api/Messaging/`](https://github.com/gaeco-ekkodale/Instance-Service/blob/main/Server/Api/Messaging/KafkaConnectionLog.cs). The .NET packages do the same for their readers.

## Assigned use cases

An admin assigns use cases to an app in PlatformConfig. The app reads and writes only these; the
router refuses writes into others ([contract, 2](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#2-onboarding)).
Every app offers them the same way.

- **Assigned** means: the state topics `ekkodale.gaeco.graph.public.<useCaseId>.current` that the
  app's own Kafka login sees. With `Gaeco.Graph.Projection`, take them from
  `IGraphProjectionProgress.Current` (`UseCases`, and `Listed` once they are known). Without it, list
  the topics with the app's login, keep the list for 10 s, and keep the last answer while the broker
  fails.
- **The path chooses the use case:** `/api/use-cases/{useCaseId}/...`. No header, no query parameter.
- **`GET /api/use-cases`** lists the assigned use cases:

  ```json
  { "listed": true, "useCases": [{ "id": "6f1c…", "name": "Demo" }] }
  ```

  `listed` is false while the app does not know its use cases yet (right after the start). A use case
  without a name in the use case projection is listed with its ID as name.
- **Refusals** are problem documents (RFC 9457, `application/problem+json`):

  | Status | When |
  |---|---|
  | 403 | The use case is not assigned to the app, or none is assigned at all. |
  | 503 with `Retry-After` | The app is still reading its assigned use cases (`listed` false). |
  | 409 | An endpoint that picks the use case itself finds several assigned and none chosen. |

- **Name** the server class that answers these `AssignedUseCases`.
- **Withdrawn means hidden.** Keep the data of a use case no longer assigned, but do not show or
  write it; delete it only once the use case no longer exists
  ([contract, 6, "Reader rules per topic"](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#reader-rules-per-topic)).
  The projection packages do this for their tables. Filter your own tables with a use case column by
  the assigned list, and delete their rows with an `IUseCaseDataOwner` (`Gaeco.UseCase.Projection`).
- **The client** reads `listed`: it says that the use cases are still being read and asks again; it
  asks a 503 again after `Retry-After` and shows the `detail` of a 403.

Reference: app-boilerplate [`Server/Api/Reading/AssignedUseCases.cs`](https://github.com/gaeco-ekkodale/app-boilerplate/blob/main/Server/Api/Reading/AssignedUseCases.cs),
[`AssignedUseCaseFilter.cs`](https://github.com/gaeco-ekkodale/app-boilerplate/blob/main/Server/Api/Reading/AssignedUseCaseFilter.cs),
[`UseCaseEndpoints.cs`](https://github.com/gaeco-ekkodale/app-boilerplate/blob/main/Server/Api/Reading/UseCaseEndpoints.cs) and
[`Client/src/api/useCases.ts`](https://github.com/gaeco-ekkodale/app-boilerplate/blob/main/Client/src/api/useCases.ts).

## Own data and projections only

gaeco is a data mesh: each app owns its data and publishes it; consumers keep their own projections
and decide what a change means for them.

- **Show only your own data** and what you project from topics anyway.
- **The consumer shows the consequences** of a change, not the producer. An app does not show how
  other apps use its data.
- **Link to other apps** instead of copying their UI or querying their data. No synchronous calls
  into another app to display something.
- The platform core (PluginHost, UseCase, Access, Platform Config) knows no particular app. An app
  may know the core.

## Save memory

- Stream; never load a whole graph, guideline, rights set or uploaded file into memory. Read from
  your database when you need it, and work in chunks.
- Apply topics in bounded chunks (the packages: up to 2000 messages or 16 MB) and bound the
  client's buffers (`fetch.max.bytes`, `max.partition.fetch.bytes`, `queued.max.messages.kbytes`).
- Write large uploads to disk or object storage as a stream, then process them from there.
- Lower throughput is fine when it saves memory.
- A .NET server can bound its heap in the compose file; the InstanceService's
  [`_docker/docker-compose.yml`](https://github.com/gaeco-ekkodale/Instance-Service/blob/main/_docker/docker-compose.yml) shows the settings (`DOTNET_gcServer=0`, `DOTNET_GCConserveMemory`,
  `DOTNET_GCHeapHardLimit`, `MALLOC_ARENA_MAX=2`).

## Dev client secrets

The client id `app-<slug>` is fixed in your compose file. The secret is a generated field of your
env schema; deployed, the AppOrchestrator creates it. Locally it comes from your files:

| Started | From |
|---|---|
| In Docker | `KEYCLOAK_CLIENT_SECRET` in `.env`; `.env.example` holds the dev value. |
| From the IDE | A .NET server: `Server/Api/appsettings.Development.json`, top-level keys `KEYCLOAK_CLIENT_ID` and `KEYCLOAK_CLIENT_SECRET`. |

- The dev values work only against the local realm and let anyone start the app without setup. Keep
  them in the repository.
- A new app picks a dev secret of its own; the local PlatformConfig Server creates the client with
  it, see [local development](01-setting-up-an-app.md#8-local-development). The apps that ship with
  gaeco have their clients in the realm export, with dev secrets of their own.

Real credentials never go into a repository: no NuGet feed credentials in `nuget.config`, no
production secrets, no private realm keys.

Next: [examples](06-examples.md).
