# 6. Examples

Short examples against the contract. They leave out authentication of users, logging,
configuration checks and tests on purpose. The Python examples are written against
`confluent-kafka` 2.16; the .NET example needs the packages `Gaeco.Graph.Contracts`,
`Gaeco.Graph.Projection` and `Gaeco.UseCase.Projection` (see [reading](03-reading.md#the-net-packages)).

All three assume the app `app-raumbuch`, i.e. the label `app.client: app-raumbuch` and the Keycloak
client `app-raumbuch`, registered as in [setting up an app](01-setting-up-an-app.md).

## Python writer

A transactional producer with a fixed `transactional.id`, created once by `start()`.
`send_snapshot` sends the complete state of one source as a snapshot batch; `set_value` sends one
user edit as a single change, with the `Version` the user saw as `BasedOn`. Rules:
[writing graph data](02-writing-graph-data.md). `KAFKA_TOKEN_ENDPOINT` is this example's own
variable: build it in your compose file from `KEYCLOAK_SERVER_HOSTNAME` and `KEYCLOAK_REALM`.

```python
"""A minimal gaeco writer: snapshot batches and single changes into the app's inbox."""
import json
import os
import uuid
from datetime import datetime, timezone

from confluent_kafka import KafkaException, Producer

CLIENT_ID = os.environ["KEYCLOAK_CLIENT_ID"]  # app-raumbuch, set by the AppOrchestrator
INBOX = f"ekkodale.gaeco.graph.inbox.{CLIENT_ID}"

LOGIN = {
    "bootstrap.servers": os.environ["KAFKA_ADDRESS"],
    "security.protocol": "SASL_PLAINTEXT",  # SASL_SSL where the operator's listener uses TLS
    "sasl.mechanism": "OAUTHBEARER",
    "sasl.oauthbearer.method": "oidc",
    "sasl.oauthbearer.client.id": CLIENT_ID,
    "sasl.oauthbearer.client.secret": os.environ["KEYCLOAK_CLIENT_SECRET"],
    # <keycloak>/realms/<realm>/protocol/openid-connect/token
    "sasl.oauthbearer.token.endpoint.url": os.environ["KAFKA_TOKEN_ENDPOINT"],
    "sasl.oauthbearer.scope": "kafka",
}

producer = None


def start():
    global producer
    producer = Producer({
        **LOGIN,
        "transactional.id": f"{CLIENT_ID}.import",  # fixed per writer, never new per start
        "transaction.timeout.ms": 900000,  # the broker allows 15 minutes
        "allow.auto.create.topics": False,
        "compression.type": "zstd",
    })
    producer.init_transactions(30)  # once: aborts what a crashed instance left open


def produce(ce_type, body):
    """One inbox event: CloudEvents headers, the (sub-)source as key, JSON without null properties."""
    body = {name: value for name, value in body.items() if value is not None}
    headers = [
        ("ce_specversion", b"1.0"),
        ("ce_type", ce_type.encode()),
        ("ce_id", str(uuid.uuid4()).encode()),
        ("ce_source", CLIENT_ID.encode()),
        ("ce_time", datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z").encode()),
        ("content-type", b"application/json"),
    ]
    key = (body.get("Source") or CLIENT_ID).encode()
    value = json.dumps(body, ensure_ascii=False).encode()
    while True:
        try:
            producer.produce(INBOX, key=key, value=value, headers=headers)
            break
        except BufferError:  # the local queue is full: let it drain
            producer.poll(1)
    producer.poll(0)


def commit():
    while True:
        try:
            producer.commit_transaction(60)
            return
        except KafkaException as exception:
            error = exception.args[0]
            if error.retriable():
                continue  # the commit may be under way: ask again
            if error.txn_requires_abort():
                producer.abort_transaction()  # nothing is visible; send again with a new BatchId
            raise  # fatal: build a new producer; the outcome of the batch is unknown


def send_snapshot(use_case_id, source, nodes, relations):
    """The complete state of one source. nodes: (id, classification, values); relations: (s, p, o)."""
    common = {"UseCaseId": use_case_id, "Source": source, "BatchId": str(uuid.uuid4())}
    producer.begin_transaction()
    try:
        for node_id, classification, values in nodes:  # nodes before the relations that use them
            produce("NodeUpserted", {**common, "NodeId": node_id, "Classification": classification, "Values": values})
        for subject, predicate, obj in relations:
            produce("RelationUpserted", {**common, "Subject": subject, "Predicate": predicate, "Object": obj})
        produce("BatchCompleted", {**common, "Mode": "Snapshot"})
    except Exception:
        producer.abort_transaction()
        raise
    commit()


def set_value(use_case_id, node_id, classification, prop, value, based_on, actor):
    """A user's edit as a single change: no BatchId, BasedOn = the Version the user saw."""
    producer.begin_transaction()
    try:
        produce("NodeUpserted", {
            "UseCaseId": use_case_id, "Actor": actor, "NodeId": node_id, "Classification": classification,
            "Values": {prop: value}, "BasedOn": based_on,
        })
    except Exception:
        producer.abort_transaction()
        raise
    commit()


if __name__ == "__main__":
    start()
    use_case = str(uuid.UUID(os.environ["USE_CASE_ID"]))  # lower-case with hyphens
    send_snapshot(use_case, "plan-a", [
        ("3fa85f64-5717-4562-b3fc-2c963f66afa6", "https://ibpdi.org/ontology/2.0/Building", {"Name": "Main building"}),
    ], [])
```

## Python Robust reader

Reads the state topic of one use case into SQLite, as in the
[Robust profile](03-reading.md#robust-your-database-keeps-the-position):

- the position and the topic id are saved with the data, in one transaction, and only if the
  position is still the one the chunk started from;
- when it starts reading the topic, it resumes only if the topic id matches, the position lies
  inside the partition and no unread message is older than the topic's `delete.retention.ms`;
  otherwise it rebuilds from the first offset with a new generation and keeps the state before the
  rebuild;
- the offsets come from the consumer. confluent-kafka for Python has no admin API on the consumer's
  connection, so a short-lived admin client asks for the topic id and `delete.retention.ms` at that
  moment, before the consumer fetches;
- it never compares the topic id while it reads. A topic recreated shorter than the position fails
  the next fetch, and a deleted topic reaches `on_error`; both restart the reader, which then
  compares the topic id;
- at the end of the committed data it saves the end offset, ends a rebuild with the sweep, and keeps
  the data if a rebuild read nothing;
- a change is a change of the content hash, so an echo that differs only in `CausedBy` is none;
  `notify` gets the keys that really changed, per chunk, and the net change at the end of a rebuild;
- a missing topic and any other failure restart it, after 1, 2, 4 … up to 60 s.

Relations are stored like nodes; show a relation only while both ends exist and are `Active`. A full
reader also skips a body that names another id than its key. For large tables, run the sweep's
delete in blocks. In a real app, the reader subscribes to the pattern of the state topics and reads
the use cases assigned to it, see [reading](03-reading.md#what-you-read).

```python
"""A minimal Robust reader: one use case's state topic into SQLite."""
import hashlib
import json
import os
import sqlite3
import time
import uuid

from confluent_kafka import Consumer, KafkaError, KafkaException, TopicCollection, TopicPartition
from confluent_kafka.admin import AdminClient, ConfigResource, ResourceType

from writer import CLIENT_ID, LOGIN  # the login of the writer example

GROUP = f"{CLIENT_ID}.state"
TOPIC = f"ekkodale.gaeco.graph.public.{uuid.UUID(os.environ['USE_CASE_ID'])}.current"
UPSERTS = {"NodeUpserted", "RelationUpserted"}  # BatchApplied and unknown types are skipped
GONE = (KafkaError.UNKNOWN_TOPIC_OR_PART, KafkaError.UNKNOWN_TOPIC_ID,
        KafkaError._UNKNOWN_PARTITION, KafkaError._UNKNOWN_TOPIC)

db = sqlite3.connect("state.db", isolation_level=None)
db.executescript("""
create table if not exists item (key text primary key, value text not null, content_hash text not null, gen integer not null);
create table if not exists item_before (key text primary key, content_hash text not null);
create table if not exists checkpoint (topic text primary key, next_offset integer not null,
    topic_id text not null, gen integer not null, rebuilding integer not null);
""")
topic_gone = False


def on_error(error):
    global topic_gone
    if error.code() in GONE:
        topic_gone = True  # deleted: librdkafka reports it only here, after about 30 s


CONSUMER = {
    **LOGIN,
    "group.id": GROUP,
    "client.id": GROUP,
    "isolation.level": "read_committed",
    "auto.offset.reset": "error",
    "enable.partition.eof": True,
    "enable.auto.commit": True,  # monitoring only: the group shows the lag ...
    "enable.auto.offset.store": False,  # ... of what is saved, see save()
    "fetch.queue.backoff.ms": 0,
    "fetch.wait.max.ms": 5000,
    "error_cb": on_error,
}


def describe():
    """The topic id and delete.retention.ms, asked once when the reader starts reading the topic."""
    with AdminClient(LOGIN) as admin:  # closed again before the consumer fetches
        topic_id = admin.describe_topics(TopicCollection([TOPIC]))[TOPIC].result().topic_id  # fails while the topic is missing
        configs = admin.describe_configs([ConfigResource(ResourceType.TOPIC, TOPIC)])
        retention = int(next(iter(configs.values())).result()["delete.retention.ms"].value)
    return str(topic_id), retention


def older_than_retention(consumer, position, end, retention):
    """Whether unread messages are older than delete.retention.ms: their tombstones may be gone."""
    if position == end:
        return False
    since = int(time.time() * 1000) - retention
    newer = consumer.offsets_for_times([TopicPartition(TOPIC, 0, since)], timeout=10)[0].offset
    return newer < 0 or position < newer


def start(consumer):
    """Resume at the saved position, or rebuild from the first offset. Runs before assign."""
    current, retention = describe()
    first, end = consumer.get_watermark_offsets(TopicPartition(TOPIC, 0), timeout=10)
    row = db.execute("select next_offset, topic_id, gen, rebuilding from checkpoint where topic = ?", (TOPIC,)).fetchone()
    if (row and row[1] == current and not row[3] and first <= row[0] <= end
            and not older_than_retention(consumer, row[0], end, retention)):
        return row[0], row[2], False
    gen = 1 + max(db.execute("select coalesce(max(gen), 0) from item").fetchone()[0], row[2] if row else 0)
    db.execute("begin")
    if not (row and row[3]):  # an interrupted rebuild keeps the state before it
        db.execute("delete from item_before")
        db.execute("insert into item_before select key, content_hash from item")
    db.execute("insert or replace into checkpoint values (?, ?, ?, ?, 1)", (TOPIC, first, current, gen))
    db.execute("commit")
    return first, gen, True


def take(chunk, message):
    """Adds a message to the chunk, the last per key counting; skips what it need not or cannot apply."""
    key = (message.key() or b"").decode()
    value = message.value()
    if not key.startswith(("node/", "rel/")):
        return  # batch/… is for the writer of the batch
    if value is None:
        chunk[key] = None  # a tombstone, whatever its ce_type
        return
    ce_type = (dict(message.headers() or []).get("ce_type") or b"").decode()
    if ce_type not in UPSERTS:
        return  # a newer contract version
    try:
        state = json.loads(value)
        if key.startswith("node/") and not (state.get("Classification") and state.get("Status")):
            raise ValueError("a node without Classification or Status")
        state.pop("CausedBy", None)  # names only what caused the last write: no content
        content = json.dumps(state, sort_keys=True, ensure_ascii=False)
        chunk[key] = (value.decode(), hashlib.sha256(content.encode()).hexdigest())
    except ValueError as exception:
        print(f"skipping {TOPIC}@{message.offset()} ({ce_type}, key {key}): {exception}")


def save(consumer, chunk, start_offset, position, gen, rebuilding):
    """Applies a chunk with its position in one transaction; returns the keys that changed."""
    changed = []
    db.execute("begin")
    for key, entry in chunk.items():
        old = db.execute("select content_hash from item where key = ?", (key,)).fetchone()
        if entry is None:
            db.execute("delete from item where key = ?", (key,))
            if old:
                changed.append(key)
        else:
            value, content_hash = entry
            db.execute("insert into item values (?, ?, ?, ?) on conflict(key) do update "
                       "set value = excluded.value, content_hash = excluded.content_hash, gen = excluded.gen",
                       (key, value, content_hash, gen))
            if not old or old[0] != content_hash:
                changed.append(key)
    moved = db.execute("update checkpoint set next_offset = ? where topic = ? and next_offset = ?",
                       (position, TOPIC, start_offset)).rowcount
    if moved != 1:
        db.execute("rollback")
        raise RuntimeError("another reader moved the position")
    db.execute("commit")
    consumer.store_offsets(offsets=[TopicPartition(TOPIC, 0, position)])  # for monitoring only
    return [] if rebuilding else changed  # a rebuild reports its net change at the end


def sweep(gen):
    """The end of a rebuild: delete what the topic no longer holds; returns the net change."""
    db.execute("begin")
    db.execute("delete from item where gen < ?", (gen,))
    changed = [key for (key,) in db.execute(
        "select b.key from item_before b left join item i on i.key = b.key "
        "where i.key is null or i.content_hash <> b.content_hash "
        "union select i.key from item i left join item_before b on b.key = i.key where b.key is null")]
    db.execute("delete from item_before")
    db.execute("update checkpoint set rebuilding = 0 where topic = ?", (TOPIC,))
    db.execute("commit")
    return changed


def notify(keys):
    for key in keys:
        print("changed", key)  # react here; side effects must be idempotent


def read():
    consumer = Consumer(CONSUMER)
    try:
        position, gen, rebuilding = start(consumer)
        consumer.assign([TopicPartition(TOPIC, 0, position)])
        saved, chunk, read_any = position, {}, False
        while not topic_gone:
            for message in consumer.consume(500, timeout=1.0):
                error = message.error()
                if error is None:
                    read_any = True
                    position = message.offset() + 1
                    take(chunk, message)
                    continue
                if error.code() != KafkaError._PARTITION_EOF:
                    raise KafkaException(error)  # also a position outside the partition: recreated
                # The end of the committed data: everything read is complete (the catch-up rule).
                position = message.offset()  # the end offset, past a commit marker
                if position != saved:
                    notify(save(consumer, chunk, saved, position, gen, rebuilding))
                    saved, chunk = position, {}
                if rebuilding:
                    if not read_any and db.execute("select 1 from item limit 1").fetchone():
                        continue  # an empty topic never replaces data: keep it and wait
                    notify(sweep(gen))
                    rebuilding = False
            if position != saved:  # a chunk before the end
                notify(save(consumer, chunk, saved, position, gen, rebuilding))
                saved, chunk = position, {}
    finally:
        consumer.close()


delay = 1
while True:
    topic_gone = False
    started = time.monotonic()
    try:
        read()  # returns when the topic is deleted; start() then compares the topic id
        delay = 1
    except Exception as exception:  # a missing or recreated topic, a database error, ...
        if db.in_transaction:
            db.execute("rollback")
        if time.monotonic() - started > 60:
            delay = 1
        print(f"reader restarts in {delay} s: {exception}")
        time.sleep(delay)
        delay = min(delay * 2, 60)
```

## .NET with the packages

`Gaeco.Graph.Projection` reads the state topics of the use cases assigned to the app.
`Gaeco.UseCase.Projection` keeps the use cases; the graph projection needs it to remove what it holds
of a use case that no longer exists. `Gaeco.Graph.Contracts` gives the topics, headers, keys and
bodies for writing; the inbox is named after the full client id `app-raumbuch`. The import
endpoint returns the batch id; the batch endpoint answers once the batch's `BatchApplied` is in the
projection. The
configuration section `Kafka` holds `Address` (`Kafka__Address` from `KAFKA_ADDRESS`) and
`TokenEndpoint`; the client comes from `KEYCLOAK_CLIENT_ID` and `KEYCLOAK_CLIENT_SECRET`. After
adding `AppDb`, add an EF Core migration for the projections' tables. Reference:
[`Gaeco.Graph.Projection`](https://github.com/gaeco-ekkodale/core-event-router/blob/main/Packages/Projection/README.md).

```csharp
using System.Text;
using Confluent.Kafka;
using Gaeco.Graph.Contracts;
using Gaeco.Graph.Projection;
using Gaeco.UseCase.Projection;
using Microsoft.EntityFrameworkCore;

var builder = WebApplication.CreateBuilder(args);
var kafka = builder.Configuration.GetSection("Kafka"); // Address, TokenEndpoint
var clientId = builder.Configuration["KEYCLOAK_CLIENT_ID"] ?? throw new InvalidOperationException("KEYCLOAK_CLIENT_ID is missing.");
var clientSecret = builder.Configuration["KEYCLOAK_CLIENT_SECRET"] ?? throw new InvalidOperationException("KEYCLOAK_CLIENT_SECRET is missing.");

void Login(ClientConfig config)
{
    config.SecurityProtocol = SecurityProtocol.SaslPlaintext; // SaslSsl where the listener uses TLS
    config.SaslMechanism = SaslMechanism.OAuthBearer;
    config.SaslOauthbearerMethod = SaslOauthbearerMethod.Oidc;
    config.SaslOauthbearerTokenEndpointUrl = kafka["TokenEndpoint"];
    config.SaslOauthbearerClientId = clientId;
    config.SaslOauthbearerClientSecret = clientSecret;
    config.SaslOauthbearerScope = "kafka";
}

builder.Services.AddDbContext<AppDb>(o => o.UseNpgsql(builder.Configuration.GetConnectionString("App")));

// The use cases: the graph projection needs them to tell a deleted use case from a withdrawn one.
builder.Services.AddUseCaseProjection<AppDb>(o =>
{
    o.ConsumerGroup = $"{clientId}.usecase";
    o.BootstrapServers = kafka["Address"];
    o.ConfigureKafka = Login;
});

// The state topics of the use cases assigned to the app.
builder.Services.AddGraphProjection<AppDb>(o =>
{
    o.ConsumerGroup = $"{clientId}.graph";
    o.BootstrapServers = kafka["Address"];
    o.ConfigureKafka = Login;
});
builder.Services.AddGraphProjectionHandler<RoomChanges>();
builder.Services.AddSingleton(_ => new GraphWriter(kafka["Address"]!, clientId, Login));

var app = builder.Build();

// Reading: the projection's tables, once the use case's topic is caught up.
app.MapGet("/use-cases/{useCaseId:guid}/rooms", (Guid useCaseId, IGraphQueries graph, IGraphProjectionProgress progress) =>
    progress.Current.Topics.TryGetValue(GraphTopics.Current(useCaseId), out var topic) && topic.CaughtUp
        ? Results.Ok(graph.Nodes
            .Where(n => n.UseCaseId == useCaseId && n.Classification == Model.Room && n.Status == NodeStatus.Active)
            .Take(100)
            .ToList())
        : Results.StatusCode(StatusCodes.Status503ServiceUnavailable));

// Writing: the complete state of one source as a snapshot batch.
app.MapPost("/use-cases/{useCaseId:guid}/import/{source}", (Guid useCaseId, string source, GraphWriter writer) =>
{
    var batchId = writer.SendSnapshot(useCaseId, source,
    [
        new NodeUpserted
        {
            UseCaseId = useCaseId,
            NodeId = "3fa85f64-5717-4562-b3fc-2c963f66afa6",
            Classification = Model.Room,
            Values = new Dictionary<string, string?> { ["Name"] = "1.04" },
        },
    ]);
    return Results.Accepted($"/use-cases/{useCaseId}/batches/{batchId}", new { batchId });
});

// The batch is visible in the use case once the projection holds its BatchApplied.
app.MapGet("/use-cases/{useCaseId:guid}/batches/{batchId}",
    async (Guid useCaseId, string batchId, IGraphQueries graph, CancellationToken cancellationToken) =>
        await graph.Batches.FirstOrDefaultAsync(b => b.UseCaseId == useCaseId && b.BatchId == batchId, cancellationToken) is { } batch
            ? Results.Ok(new { batch.Nodes, batch.Relations, batch.Conflicts })
            : Results.NotFound());

app.Run();

static class Model
{
    public const string Room = "https://ibpdi.org/ontology/2.0/Room";
}

public sealed class AppDb(DbContextOptions<AppDb> options) : DbContext(options)
{
    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        modelBuilder.ApplyUseCaseProjection(tablePrefix: "usecase_");
        modelBuilder.ApplyGraphProjection(tablePrefix: "graph_");
    }
}

/// <summary>Change notifications: per use case and applied batch, in its transaction.</summary>
public sealed class RoomChanges(ILogger<RoomChanges> logger) : IGraphProjectionHandler
{
    public Task OnBatchAppliedAsync(GraphChanges changes, CancellationToken cancellationToken)
    {
        logger.LogInformation("{UseCase}: {Upserted} nodes changed, {Deleted} deleted",
            changes.UseCaseId, changes.UpsertedNodes.Count, changes.DeletedNodes.Count);
        return Task.CompletedTask;
    }
}

/// <summary>Writes batches into the app's inbox, one Kafka transaction each.</summary>
public sealed class GraphWriter : IDisposable
{
    private readonly IProducer<string, byte[]> _producer;
    private readonly string _clientId;
    private readonly object _gate = new();

    public GraphWriter(string address, string clientId, Action<ClientConfig> login)
    {
        _clientId = clientId;
        var config = new ProducerConfig
        {
            BootstrapServers = address,
            TransactionalId = $"{clientId}.import", // fixed per writer
            TransactionTimeoutMs = 900_000,
            AllowAutoCreateTopics = false,
            CompressionType = CompressionType.Zstd,
        };
        login(config);
        _producer = new ProducerBuilder<string, byte[]>(config).Build();
        _producer.InitTransactions(TimeSpan.FromSeconds(30));
    }

    /// <summary>Sends one snapshot batch and returns its id, a new one per attempt.</summary>
    public string SendSnapshot(Guid useCaseId, string source, IEnumerable<NodeUpserted> nodes)
    {
        var batchId = Guid.NewGuid().ToString();
        lock (_gate) // one transaction at a time per producer
        {
            _producer.BeginTransaction();
            try
            {
                foreach (var node in nodes)
                    Produce(node with { UseCaseId = useCaseId, Source = source, BatchId = batchId });
                Produce(new BatchCompleted { UseCaseId = useCaseId, Source = source, BatchId = batchId, Mode = BatchMode.Snapshot });
            }
            catch
            {
                _producer.AbortTransaction();
                throw;
            }
            Commit();
        }
        return batchId;
    }

    private void Commit()
    {
        while (true)
        {
            try
            {
                _producer.CommitTransaction(TimeSpan.FromSeconds(60));
                return;
            }
            catch (KafkaRetriableException)
            {
                // The commit may be under way: ask again.
            }
            catch (KafkaTxnRequiresAbortException)
            {
                _producer.AbortTransaction(); // nothing is visible: send again with a new BatchId
                throw;
            }
            // A fatal error (e.g. fenced) passes: build a new producer; the outcome is unknown.
        }
    }

    private void Produce(InboxEvent body)
    {
        var headers = new Headers();
        foreach (var (name, value) in GraphHeaders.Create(GraphEventTypes.Of(body), _clientId))
            headers.Add(name, Encoding.UTF8.GetBytes(value));
        _producer.Produce(GraphTopics.Inbox(_clientId), new Message<string, byte[]> // ekkodale.gaeco.graph.inbox.app-raumbuch
        {
            Key = GraphKeys.ForInbox(_clientId, body),
            Value = GraphJson.SerializeToUtf8Bytes(body),
            Headers = headers,
        });
    }

    public void Dispose() => _producer.Dispose();
}
```

The other service topics work the same way with `AddGuidelineProjection`, `AddAccessProjection`
and `AddOntologyProjection`; see [reading](03-reading.md#the-net-packages).
