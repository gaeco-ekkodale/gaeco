# Building gaeco apps

This guide is for everyone who builds an app (a module) for gaeco, in any language. Follow the
pages in order: they take you from an empty repository to an app that is registered, writes graph
data, reads the views it needs and shows its UI in the shell. The template
[app-boilerplate](https://github.com/gaeco-ekkodale/app-boilerplate) implements every page as a
working app to copy.

The wire contract itself (topics, headers, keys, bodies, rules) lives in the **EventRouter
repository**: [`docs/contract.md`](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md), with
[`docs/asyncapi.yaml`](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/asyncapi.yaml) and the JSON Schemas in
[`docs/schemas/`](https://github.com/gaeco-ekkodale/core-event-router/tree/main/docs/developer/schemas). This guide explains and connects; for every
rule it links there. Where the two seem to differ, the contract counts.

## What an app is

An app is a service with its own data. It usually has two parts:

- **A backend** in any language. It writes what its sources and users say about the graph, and it
  reads the views and the platform data it needs, all through Kafka.
- **A UI plugin** (optional). The PluginHost loads it with Module Federation and shows it in the
  shell. The user logs in once, at the shell.

An app talks to the rest of gaeco only through Kafka topics and its own HTTP API. It never calls
another app to show or check data.

## The architecture in one picture

```
                          writes                                    reads
 App A    ──▶ ekkodale.gaeco.graph.inbox.app-a ─────────┐                ┌──▶ ekkodale.gaeco.graph.public.<useCaseId1>.current
 App B    ──▶ ekkodale.gaeco.graph.inbox.app-b ─────────┼─▶ Event Router ─┼──▶ ekkodale.gaeco.graph.public.<useCaseId2>.current
 Instance ──▶ ekkodale.gaeco.graph.inbox.core-instance ─┘        ▲        └──▶ ...  (one state topic per use case)
                                                                 │ rights, model, use cases
 AccessService    ──▶ ekkodale.gaeco.core-access.public.classificationrights, ekkodale.gaeco.core-access.public.usergroups
 GuidelineService ──▶ ekkodale.gaeco.core-guideline.public.guidelines
 OntologyService  ──▶ ekkodale.gaeco.core-ontology.public.ontologies
 UseCaseService   ──▶ ekkodale.gaeco.core-use-case.public.usecases
                       (service topics: compacted, every app may read them)
```

- **One graph.** The event router keeps one graph of nodes and relations for the whole platform.
- **Each app writes into its own inbox.** The broker lets an app write only there, so the router
  knows for sure which app a change comes from. The router checks each change against the rights of
  the use case it names and merges it into the graph.
- **A use case is a view.** Each use case has a state topic. It holds every node whose
  classification the use case may read, with only the properties it may read, and every relation
  whose two ends it may read. Nodes belong to no use case.
- **The platform services publish directly.** Access, Guideline, Ontology and UseCase write their
  own compacted service topics. Only graph data goes through the router.
- **No return channel.** The router writes nothing back to an app. Batches, rejections and
  conflicts are visible in the router UI (the plugin "Event Router"). An app sees the effect of its
  writes on the state topics.

## Pages

| Page | What |
|---|---|
| [1. Setting up an app](01-setting-up-an-app.md) | The identity `app-<slug>`, the compose labels, what the PlatformConfig Server creates, the models in `gaeco/`, the Kafka login and rights, configuration, the package for the AppOrchestrator, local development, the app's demo data. |
| [2. Writing graph data](02-writing-graph-data.md) | The inbox, the three rules, batches and single changes, producer settings, conflicts and rejections. |
| [3. Reading](03-reading.md) | State and service topics, the catch-up rule, the Basic and Robust reading profiles, the .NET packages. |
| [4. Service topics](04-service-topics.md) | What guidelines, access rights, user groups, use cases and ontologies give an app, and how to use them. |
| [5. UI and platform conventions](05-ui-and-platform-conventions.md) | The plugin in the shell, host colours, the progress hub and snackbar, assigned use cases, logging, data mesh in the UI, memory, dev secrets. |
| [6. Examples](06-examples.md) | A writer and a Robust reader in Python, and a .NET backend with the packages. |
| [7. Viewers](07-viewers.md) | App or viewer per container, the viewer labels, the props (`selection`, `select`, `FileViewer`, `showFile`), the selection in the URL, the viewer bar, a file in the viewer bar, files as `blob:` URLs. |

## Where the details are

| Document | What it holds |
|---|---|
| [EventRouter `docs/contract.md`](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md) | The rules: onboarding, topics, message format, writing, reading. |
| [EventRouter `docs/asyncapi.yaml`](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/asyncapi.yaml) | Every topic as AsyncAPI 3.0: key, settings, headers, messages, login. |
| [EventRouter `docs/schemas/`](https://github.com/gaeco-ekkodale/core-event-router/tree/main/docs/developer/schemas) | A JSON Schema for every message body. |
| [`Gaeco.Graph.Contracts`](https://github.com/gaeco-ekkodale/core-event-router/blob/main/Packages/Contracts/README.md), [`Gaeco.Graph.Projection`](https://github.com/gaeco-ekkodale/core-event-router/blob/main/Packages/Projection/README.md) | The graph contract as .NET types, and the ready-made Robust reader of the state topics. |
| [`Gaeco.Access.Contracts`](https://github.com/gaeco-ekkodale/Access-Service/blob/main/Packages/Contracts/README.md), [`Gaeco.Guideline.Contracts`](https://github.com/gaeco-ekkodale/Guideline-Service/blob/main/Packages/Contracts/README.md), [`Gaeco.Ontology.Contracts`](https://github.com/gaeco-ekkodale/Ontology-Service/blob/main/Packages/Contracts/README.md), [`Gaeco.UseCase.Contracts`](https://github.com/gaeco-ekkodale/UseCase-Service/blob/main/Packages/Contracts/README.md) | The bodies of each service topic in full. |
| [PlatformConfig, App registration](https://github.com/gaeco-ekkodale/PlatformConfig/blob/main/docs/developer/06-app-registration.md) | Labels, owners of names, what is created in Keycloak and Kafka, models, local mode, page Apps. |
| [AppOrchestrator, Managing stacks](https://github.com/gaeco-ekkodale/AppOrchestrator/blob/main/docs/user/01-stacks.md) | Stacks, packages, platform registration and snapshots. |
| [Keycloak clients per app](../keycloak/own-keycloak-client.md) | How a plugin gets its token, and standalone development. |
