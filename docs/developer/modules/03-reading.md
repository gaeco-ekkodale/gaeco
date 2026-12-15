# 3. Reading

An app reads the graph from the state topics of its use cases and the platform data from the
service topics. The rules are in [contract, 6. Reading](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#6-reading).

## What you read

| Topic | Writer | Key | What |
|---|---|---|---|
| `ekkodale.gaeco.graph.public.<useCaseId>.current` | event router | `node/<id>`, `rel/<s>/<p>/<o>`, `batch/<batchId>` | The graph as this use case may see it. |
| `ekkodale.gaeco.core-guideline.public.guidelines` | GuidelineService | `guideline/…`, `classification/…` | Classifications and their properties. |
| `ekkodale.gaeco.core-access.public.classificationrights` | AccessService | `<useCaseId>/<userGroupId>/<classification>` | Property rights per use case and user group. |
| `ekkodale.gaeco.core-access.public.usergroups` | AccessService | `<userGroupId>` | User group ids, names and paths. |
| `ekkodale.gaeco.core-use-case.public.usecases` | UseCaseService | `<useCaseId>` | The use cases. |
| `ekkodale.gaeco.core-ontology.public.ontologies` | OntologyService | `<ontologyId>` | Classes, hierarchy, predicates, allowed relations. |

What each service topic gives you: [service topics](04-service-topics.md). Read only what you need:
an app that shows one use case reads one state topic.

**Which state topics.** The ones of the use cases assigned to your app. An admin assigns them in
PlatformConfig, which gives your client the right to read their state topics
([reader rules per topic](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#reader-rules-per-topic)):

- subscribe to the pattern of the state topics (`GraphTopics.CurrentPattern`); the broker shows your
  client only the topics it may read, so the topics you get are your use cases. A use case assigned
  later appears with the next topic refresh;
- a topic you no longer see (assignment withdrawn, topic deleted or lost) is revoked: hide its use
  case (stop showing and writing it) and keep what you hold of it; read on when it is assigned again;
- delete what you hold of a hidden use case only once the use case no longer exists on the use case
  topic (for some minutes, while you are caught up there).

## How every topic you read behaves

All of them are **compacted, single-writer, one partition**
([compacted topics](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#compacted-topics)):

- **Each message is the full state of its key.** Upsert by key; never merge with what you had.
- **A delete is a tombstone**: a message with an empty value. Recognize it by the empty value alone
  and take the ids from the key. Tombstones stay for the topic's `delete.retention.ms` (7 days).
- **Only the latest message per key is guaranteed.** Earlier states may be gone.
- **There is no order between keys.** A relation can come before its ends, a classification before
  its guideline's header. Store every message by its key; use no foreign keys that assume an order.
- **Keys with several parts** are percent-encoded per part. Split at `/`, then decode each part
  ([keys](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#keys)).
- **The key is the identity.** An id missing from the body comes from the key; skip a body that
  names another id than its key.
- **Decode the body with a standard JSON parser.** Accept any valid JSON escape: the gaeco services
  write a character outside the Basic Multilingual Plane, e.g. an emoji, as the escape of its UTF-16
  surrogate pair ([body rules](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#body-json-rules)).
- **Skip what you don't know**: a value under an unknown `ce_type`, a tombstone whose key has none of
  the key shapes of its topic, unknown headers, unknown body properties. They belong to a newer
  contract version. Check the type before the key. A message you cannot decode is skipped and logged;
  it never stops the reader.
- **Read with `isolation.level=read_committed`.** Then you never see an aborted transaction. Never
  produce to these topics.

## The catch-up rule

On a topic with one writer, every transaction you have seen is complete once you have read to the
end of the committed data: the partition EOF under `read_committed`
([contract](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#the-catch-up-rule)).

- Before that point, a poll may have cut a transaction in half. Apply in chunks as you like.
- Wait until you have caught up before anything that needs completeness: saying "up to date",
  treating a missing node, right or class as absent, cross-checks, recomputing derived data, and
  anything destructive that follows from them.

The service topics have no end markers (no `BatchCompleted`, no "published" event). One action of a
service is one transaction, so the catch-up rule is all you need.

## The state topic of a use case

| `ce_type` | Key | Do |
|---|---|---|
| `NodeUpserted` | `node/<id>` | Store the `NodeState`: `Classification`, `Version`, `Status`, `Values`, `Sources`, `CausedBy`, and `Archived` (`By`, `At`, `Cause`) when archived. |
| `RelationUpserted` | `rel/<s>/<p>/<o>` | Store the `RelationState`. |
| tombstone | `node/…`, `rel/…` | Delete by key. |
| `BatchApplied` | `batch/<batchId>` | Only for the writer of the batch: it is visible now. Others skip it. |

- `Values` holds only the properties this use case may read: a string, `null` for "explicitly
  empty", absent when no source sets it.
- A node is archived, not tombstoned, when it no longer exists (`Status: Archived`). A node or
  relation gets a tombstone when the use case may no longer read it, or when the use case is
  deleted. A relation also gets one when no source asserts it any more.
- **Relations before their ends.** Keep a relation even while an end is missing. Show it only while
  both ends exist and are `Active`.
- Skip a `NodeState` without `Classification` or `Status`.
- `Version` is what you send as `BasedOn` when a user edits the node.

The bodies: [`schemas/state/`](https://github.com/gaeco-ekkodale/core-event-router/tree/main/docs/developer/schemas/state),
[state topic events](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#state-topic-events).

## Reading profiles

Two ways to keep your read position
([reading profiles](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#reading-profiles)).

### Basic: Kafka keeps the position

- A consumer group `app-<slug>.<purpose>`, `auto.offset.reset=earliest`. Commit after you have
  applied the messages.
- Upsert by key, delete by key on a tombstone.
- If your data is lost: clear your store, reset the group to the earliest offset (or use a new group
  id) and read again. Do the same if your committed offset is behind the end and older than the
  topic's `delete.retention.ms` (`offsetsForTimes`): compaction may have removed deletes you have
  not read.
- It does not notice a topic that was deleted and recreated. Use Robust if that matters.

Basic is enough for a cache you can throw away, a script or a prototype.

### Robust: your database keeps the position

This is what the gaeco services and the .NET projection packages do. The contract's rules 1 to 10
are the full list; in short:

| Step | What |
|---|---|
| Client | `isolation.level=read_committed`, `auto.offset.reset=error` (`none` in the Java client), `enable.partition.eof=true`, `enable.auto.offset.store=false`, `fetch.queue.backoff.ms=0`, `fetch.wait.max.ms=5000`, `client.id` = your consumer group. Assign partition 0 yourself; no group rebalance is needed. |
| Broker requests | No admin client of its own. Take offsets from the consumer's own methods (watermarks, `offsetsForTimes`). Only the topic id (`DescribeTopics`) and `delete.retention.ms` (`DescribeConfigs`) need the admin API: use it on the consumer's own connection (.NET: `DependentAdminClientBuilder(consumer.Handle)`). Such a request may wait behind a held fetch, up to `fetch.wait.max.ms`. That is fine, because you ask only when you start reading a topic. |
| Save | The next offset, the **topic id**, a generation and a rebuild mark, in your database, in the same transaction as the data. Save only if the stored offset is still the one the chunk started from; otherwise roll back and start over. So two readers on one database never both apply a chunk. |
| Start | When you start reading a topic (at start, after a restart, and for a use case or a topic that appears later), get its topic id and its first and end offset. Resume only if the topic id matches and the saved offset lies between them; otherwise rebuild. Rebuild also if the saved offset is behind the end and older than the topic's `delete.retention.ms`: read the setting and ask `offsetsForTimes` for now minus it; no offset, or one after yours, means unread messages are older. At the end offset nothing was missed, however old. |
| Topic id | Compare it only when you start reading a topic, never while you read and never on a timer. A topic recreated empty or shorter than your position fails the next fetch (offset out of range). A deleted topic reaches the error handler (below). Both restart the reader, which then compares the topic id. The gap: a topic deleted and recreated within about 30 s and filled past your position is read on at the old offset. |
| Waiting | The broker answers a fetch as soon as data arrives, so the long `fetch.wait.max.ms` only means fewer empty answers. You are at the end when your position equals the high watermark of the last fetch answer; the EOF event comes only with the next empty answer. |
| Deleted topic | librdkafka reports a deleted topic after about 30 s (`topic.metadata.propagation.max.ms`) only to the error handler (e.g. `UnknownTopicOrPart`, `Local_UnknownPartition`), not from `Consume`. Restart on it. |
| Chunks | Apply what you have fetched in one database transaction (the packages: up to 2000 messages or 16 MB). Per key, the last message of the chunk counts. Upsert set-based; an upsert with unchanged content is no change and only takes the current generation. Compare what you project, not the body as written, so the order of the properties in a body, and properties you don't project, make no difference. The service projections store `content_hash`, the SHA-256 of the projected content as JSON; the graph projection compares its columns. |
| Rebuild | Read the topic from its first offset under a new generation, into your live tables, without change notifications. At the end of the committed data, delete what has an older generation (in blocks, e.g. 1000 per transaction). The data stays readable meanwhile. Keep the state before the rebuild, so an interrupted rebuild resumes at its saved position and loses nothing; or start the rebuild again. |
| Empty topic | If a rebuild reaches the end without having read a single message, keep your data and wait. An empty topic never replaces existing data (e.g. after the broker lost its data, until the writer publishes again). With no data, you are caught up at once. |
| Progress | You are caught up only while your saved position is the end of the topic. At the end, save the end offset, past the commit marker. Pending = end offset − saved position, 0 once caught up. |
| Monitoring commit | Commit the saved position to your consumer group only so the lag can be monitored; never resume from it. With librdkafka: `enable.auto.commit=true`, store the offset after each save, and the end offset at the end of the topic, so the lag shows 0. |
| Change notifications | If your app reacts to changes: once per chunk, after saving, in the same transaction; only the last message per key counts, compared with what you stored before. An upsert that changes nothing, or a tombstone of a key you don't have, is no change. The packages keep one list per kind of change (e.g. upserted nodes, deleted nodes), each in message order; the order between kinds is not kept, and each key is in one list at most. A notification is a fact about its own key: answer questions across keys only once caught up. At the end of a rebuild, notify only the **net change** against your state before the rebuild. |
| Errors | A missing topic is looked for again as [above](#what-you-read). Any other failure rolls back the chunk and restarts the reader from its saved position, with a growing delay up to 60 s; show the last error. |

## The .NET packages

The ready-made option. Each is a Robust reader into your own PostgreSQL database through EF Core,
with queries, hooks for change notifications and a progress object.

| Package | Topic(s) | Register | Query | Progress |
|---|---|---|---|---|
| [`Gaeco.Graph.Projection`](https://github.com/gaeco-ekkodale/core-event-router/blob/main/Packages/Projection/README.md) | state topics of the use cases assigned to the app | `AddGraphProjection<TDb>`, with `AddUseCaseProjection<TDb>` | `IGraphQueries` (`Nodes`, `Relations`, `VisibleRelations`, `Batches`) | `IGraphProjectionProgress` |
| [`Gaeco.Guideline.Projection`](https://github.com/gaeco-ekkodale/Guideline-Service/blob/main/Packages/Projection/README.md) | guidelines | `AddGuidelineProjection<TDb>` | `IGuidelineCatalog`, `IGuidelineQueries` | `IGuidelineProjectionProgress` |
| [`Gaeco.Access.Projection`](https://github.com/gaeco-ekkodale/Access-Service/blob/main/Packages/Projection/README.md) | rights, user groups | `AddAccessProjection<TDb>` | `IAccessCatalog`, `IAccessQueries` | `IAccessProjectionProgress` |
| [`Gaeco.UseCase.Projection`](https://github.com/gaeco-ekkodale/UseCase-Service/blob/main/Packages/Projection/README.md) | use cases | `AddUseCaseProjection<TDb>` | `IUseCaseCatalog`, `IUseCaseQueries` | `IUseCaseProjectionProgress` |
| [`Gaeco.Ontology.Projection`](https://github.com/gaeco-ekkodale/Ontology-Service/blob/main/Packages/Projection/README.md) | ontologies | `AddOntologyProjection<TDb>` | `IOntologyCatalog`, `IOntologyQueries` | `IOntologyProjectionProgress` |

All five work the same way:

- **Register** with `AddXProjection<TDb>(o => …)`: `ConsumerGroup` (`app-<slug>.<purpose>`, also the
  Kafka client id) and `BootstrapServers` (from `KAFKA_ADDRESS`) are required; `ConfigureKafka` adds
  the login of [setting up, 5](01-setting-up-an-app.md#5-the-kafka-login). The package sets the
  reading settings (`isolation.level`, `auto.offset.reset`, `enable.partition.eof`, the offset
  store and commit, group and client id) after `ConfigureKafka`, so you cannot override them. In
  `OnModelCreating` call `modelBuilder.ApplyXProjection(tablePrefix, schema)`, then add an EF Core
  migration.
- **Query** through untracked `IQueryable`s of your own DbContext, so they join with your tables in
  one SQL query. Only the package writes its tables.
- **React** with `AddXProjectionHandler<THandler>()`: `OnBatchAppliedAsync(changes, …)` once per
  applied chunk that changed something, in its transaction; optionally `OnCaughtUpAsync(…)` each
  time the reader reaches the end of a topic. `changes` has one list per kind of change, each in
  message order; the order between the lists is not kept. A change is a change of the projected
  content: an upsert with the same content raises nothing. Put anything that needs completeness (a
  question across keys, a delete that follows from an absence) into `OnCaughtUpAsync`, not into the
  per-chunk hook.
- **Progress**: `Current` with `Topics` (per topic `Position`, `Pending`, `Rebuilding`,
  `CaughtUp`), the totals `CaughtUp`, `Rebuilding`, `Pending`, and `LastError`; the event `Changed`
  is raised after `Current` changed.
- PostgreSQL only (Npgsql). The readers target .NET 10; the contract packages `Gaeco.Graph.Contracts`,
  `Gaeco.Access.Contracts`, `Gaeco.Guideline.Contracts`, `Gaeco.Ontology.Contracts` and `Gaeco.UseCase.Contracts` target .NET 8 and 10 and
  give you the topic names, settings, headers, keys and bodies as .NET types (see below).
- One running reader per database. A second one only takes turns.
- A migration that rewrites a table (e.g. a collation or type change) ends with `ANALYZE` on that
  table; otherwise the planner works with empty statistics until autovacuum runs.
- The packages are not on a public NuGet feed; their source is in the repositories linked above.
  Without them, use any Kafka client.

**`Gaeco.Graph.Projection` reads the use cases assigned to the app.** It subscribes to the pattern of
the state topics and reads what the broker shows the client; the app configures no use case id.
`IGraphProjectionProgress.Current.UseCases` lists them, complete once `Listed` is true. It needs
`Gaeco.UseCase.Projection` (`AddUseCaseProjection`): only a use case that no longer exists loses its
rows; a withdrawn one is hidden and keeps them. See
[examples](06-examples.md#net-with-the-packages). It stores:

- per node `Classification`, `Status`, `Version`, `Values`, `Sources`, `CausedBy` and, while
  archived, `ArchivedBy`, `ArchivedAt` and `ArchivedCause`;
- per relation its `Version`;
- per `BatchApplied` a row in `IGraphQueries.Batches`: `BatchId`, `App`, `Source`, `Nodes`,
  `Relations`, `Conflicts`.

A writer learns from it that its write was handled: a batch once `Batches` holds its `BatchId` in
the use case, a single change once the node's `CausedBy` is its `ce_id`. A state that differs only in
`CausedBy`, and a `BatchApplied`, raise no change notification.

**The contract packages** have the same shape for every service topic. `X` is `Access`, `Guideline`,
`Ontology` or `UseCase`:

| Type | What |
|---|---|
| `XTopics` | The topic names, `Partitions` and `Configs`. |
| `XEventTypes` | The values of `ce_type`, and `IsKnown(type)`. |
| `XEventHeaders` | The header names; `Create(type, source, time, tombstone = false)` writes them. |
| `XEventKeys` | `<Thing>(…)` builds a key, e.g. `GuidelineEventKeys.Classification(guidelineId, identifier)`; `TryParse<Thing>(…)` reads it back and never throws. |
| `XEventJson` | The JSON options, `Serialize`, `SerializeToUtf8Bytes` and `Deserialize<T>`; `Read(key, type, value)` reads a message as the contract says (a `null` value is a tombstone, the key is the identity) and returns `null` for a type of a newer contract version, which you skip. |

`Gaeco.Graph.Contracts` has `GraphTopics`, `GraphEventTypes`, `GraphHeaders.Create`, `GraphKeys` (`Node`,
`Relation`, `Batch`, `ForInbox`, `TryParse`) and `GraphJson.ReadState(key, type, value)`. Details:
[`Gaeco.Graph.Contracts`](https://github.com/gaeco-ekkodale/core-event-router/blob/main/Packages/Contracts/README.md) and the package READMEs linked in
[service topics](04-service-topics.md).

## Any Kafka client

You need nothing from gaeco but the contract. With librdkafka-based clients the Robust profile is
about 200 lines; [examples](06-examples.md#python-robust-reader) has one in Python.

Next: [service topics](04-service-topics.md).
