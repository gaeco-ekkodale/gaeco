# 2. Writing graph data

An app says what its sources and users know about the graph by writing into its inbox. The rules
are in [contract, 4. Message format](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#4-message-format) and
[5. Writing graph changes](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#5-writing-graph-changes); the
bodies in [`schemas/inbox/`](https://github.com/gaeco-ekkodale/core-event-router/tree/main/docs/developer/schemas/inbox). This page puts them in the
order you need them.

## The inbox

- Topic `ekkodale.gaeco.graph.inbox.app-<slug>`, one partition. The PlatformConfig Server creates it for the label
  `app.client.inbox`; you only write.
- The event router applies it. It takes your app from the topic name, which the ACLs make
  unforgeable.
- It is a delivery channel, not a history: `cleanup.policy=delete`, 7 days. It is never compacted.
  A delete is an explicit `NodeDeleted` or `RelationDeleted` event, never a tombstone.

## A message

| Part | What to write | Rule |
|---|---|---|
| Key | `Source` when you set one, otherwise `app-<slug>` | [Keys](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#keys) |
| Headers | `ce_specversion=1.0`, `ce_type`, `ce_id` (a new GUID per event), `ce_source=app-<slug>`, `ce_time` (RFC 3339, UTC), `content-type=application/json` | [Headers](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#headers) |
| Body | One JSON object, PascalCase, null properties omitted, ids as non-empty strings, values as strings | [Body: JSON rules](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#body-json-rules) |

Every inbox event has these fields ([table](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#fields-of-every-inbox-event)):

| Field | When |
|---|---|
| `UseCaseId` | Always. The use case the change comes through, a GUID written lower-case with hyphens; its rights decide. |
| `Source` | Optional. A sub-source of your app, e.g. one import file or one external system. The router keeps existence, values and relations per effective source `app-<slug>/<Source>` (or `app-<slug>` without it). |
| `Actor` | The Keycloak `sub` of the user, for edits by a user. |
| `BatchId` | In a batch. |
| `BasedOn` | The node `Version` the user saw, for edits of an existing node. |

The event types are `NodeUpserted`, `NodeDeleted`, `RelationUpserted`, `RelationDeleted` and
`BatchCompleted` ([event types](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#event-types)). A node's
`Classification` is the guideline classification identifier, and the keys of `Values` are property
identifiers, see [service topics](04-service-topics.md#guidelines). A relation's `Predicate` is the
full URI of an ontology object property.

## The three rules

They are the same for an importer and for an app with users
([contract](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#three-rules)):

1. **A snapshot batch is complete.** What it no longer contains (a node, a relation, a property of a
   node) your source withdraws.
2. **A change contains only what changes.** The properties in `Values` are set; `null` means "this
   field is empty". A `Status` is a change like a value. Everything else stays.
3. **`…Deleted` withdraws your own statement**, like leaving it out of a snapshot batch, for one node
   or relation.

So `null` in `Values` never removes your statement about a property: it states that the field is
empty. To stop stating a value, leave the property out of your next snapshot batch.

## Withdraw or archive

They differ once several sources know a node
([contract](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#withdraw-or-archive)):

| | Withdraw | Archive |
|---|---|---|
| Means | "My data no longer contains it." | "It no longer exists in the real world." |
| How | Leave it out of a snapshot batch, or `NodeDeleted` | `NodeUpserted` with `"Status": "Archived"`, normally with `BasedOn` |
| Typical writer | An importer | A user |
| Effect | The node stays active while another source knows it. | Archived for everyone. |
| Back | When a source delivers it again | `"Status": "Active"` |

An app never physically deletes anything from the graph. An archived node stays on the state
topics with `Status: Archived`.

## Batches

Use a batch when events belong together. There are two kinds
([contract](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#batches)):

| | Snapshot batch (`Mode: Snapshot`, default) | Change batch (`Mode: Changes`) |
|---|---|---|
| For | An import: the complete state of a source in a use case | Changes collected by an app, e.g. one value on 50 rooms |
| Left out | Withdrawn | Unchanged |
| `BasedOn`, `Status` | Not allowed | Allowed |
| Empty | Removes the source from the use case | Does nothing |

**One batch is one Kafka transaction:**

1. `BeginTransaction`.
2. Every event with the same `BatchId` (a new id per attempt), `UseCaseId` and `Source`. Write nodes
   before the relations that use them.
3. Last, `BatchCompleted` with the `BatchId` and the `Mode`.
4. `CommitTransaction`.

Put exactly one batch into a transaction. The router applies a batch only after it has read its
`BatchCompleted`, and then all or nothing. To abort a batch, abort the transaction; nobody ever sees
it.

## Single changes

A single change is one event without `BatchId`, e.g. one edit by a user. The router applies it at
once ([contract](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#single-changes)). Send it as a one-message
transaction with your transactional producer, or with a plain idempotent producer
(`enable.idempotence=true`). Several changes that belong together go as a change batch.

## Producer settings

| Setting | Value | Why |
|---|---|---|
| `transactional.id` | `app-<slug>.<purpose>`, fixed per writer, e.g. `app-raumbuch.import` | Kafka fences an older producer with the same id. Never generate one per start: a transaction a crash left open would block your inbox until it times out. |
| `InitTransactions` | Once, when the producer is created | Aborts the transaction a crashed instance left open, and fences it. |
| `allow.auto.create.topics` | `false` | The inbox exists once the app is registered. The producer must never try to create a topic. |
| `transaction.timeout.ms` | Up to `900000` for long batches | The client default is 60 s. The broker allows at most 15 minutes and aborts a transaction that takes longer. |
| `compression.type` | `zstd` (recommended) | The gaeco services use it. |
| Message size | Under 1 MiB | |

An open transaction holds back everything behind it in your inbox, your single changes included.
Keep batches short.

### Commit errors

| The commit fails with | Do |
|---|---|
| A retriable error | Call `CommitTransaction` again. The commit may already be under way. |
| An error that requires an abort | `AbortTransaction`. Nothing of the batch is visible. Send it again with a new `BatchId`. |
| A fatal error (e.g. fenced) | Dispose the producer and create a new one (`InitTransactions` again). The outcome of the batch is unknown. |
| An error while producing, before the commit | `AbortTransaction`, then as above. |

When the outcome is unknown, a snapshot batch can simply be sent again: it states the same complete
state. For a change batch, look for its `BatchApplied` (key `batch/<BatchId>`) on your use case's
state topic before you send it again.

## What happens to your write

- **Accepted.** The router applies the batch or change, raises each changed node's `Version` and
  writes the result to the state topic of every use case that may read it, one transaction per
  batch. Your writing use case, and every use case the batch changed, gets a `BatchApplied` for the
  batch in the same transaction.
- **Conflict.** Two writers changed the same property of a node since the `BasedOn` version (or,
  without `BasedOn`, since what you said last). The value in effect stays, the rest of your change is
  applied, and the router keeps an **open conflict**, resolved in the router UI. A conflict never
  rejects a batch. An archived node that a source changes also opens a conflict.
- **Rejected.** The whole batch, with up to 50 reasons, visible in the router UI. The reasons are in
  [contract, what the router rejects](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#what-the-router-rejects):
  an invalid body (e.g. an empty id, or a `BatchCompleted` without `BatchId`), a wrong use case, an
  unknown classification or property, missing rights, a reclassification, `BasedOn` on an unknown
  node, a relation with an unknown subject, or `BasedOn` or `Status` in a snapshot batch.
  Withdrawing needs no right; `Status` needs Write on the classification.
- **Skipped.** A message without `ce_type` or with an unknown one is counted, not rejected.

How you learn that your write was handled, on your use case's state topic:

| You wrote | Handled once | With `Gaeco.Graph.Projection` |
|---|---|---|
| A batch | `BatchApplied` under `batch/<BatchId>` is there. It counts the nodes, relations and open conflicts of the batch. | `IGraphQueries.Batches` holds the `BatchId` in the use case. |
| A single change | The node's state has `CausedBy` = your `ce_id`. The router echoes it also when nothing changed or the change was rejected. | The node's `CausedBy` is your `ce_id`. |

For a single change this tells you that it was handled, not how. A rejected batch gets no
`BatchApplied`; its reasons are in the router UI.

The router does not check:

- value formats: every value is a string. Format them invariantly (`.` as decimal separator,
  `true`/`false`, ISO 8601 dates) and use the property's `StorageType` to validate input;
- whether the ontology allows a predicate between two classes. Offer only allowed relations in your
  UI, see [ontologies](04-service-topics.md#ontologies);
- the rights of the user in `Actor`: the router checks only the use case. Your app checks the user,
  see [access rights](04-service-topics.md#access-rights).

Batches, rejections and open conflicts are shown in the plugin "Event Router"; resolving a conflict
needs its role `admin`.

Next: [reading](03-reading.md). A complete writer is in [examples](06-examples.md#python-writer).
