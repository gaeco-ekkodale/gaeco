# 4. Service topics

The platform services publish their data on compacted topics that every app may read. They give an
app the model (what may exist), the rights (who may see and change what) and the use cases. Read them
as described in [reading](03-reading.md); the catch-up rule applies to each. The bodies are in the
package READMEs linked below and in [`docs/schemas/`](https://github.com/gaeco-ekkodale/core-event-router/tree/main/docs/developer/schemas); the
overview is in [contract, 3. Topics](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#3-topics), the reader
rules in [reader rules per topic](https://github.com/gaeco-ekkodale/core-event-router/blob/main/docs/developer/06-contract.md#reader-rules-per-topic).

| Topic | Gives you | You use it to |
|---|---|---|
| `ekkodale.gaeco.core-guideline.public.guidelines` | Classifications with their properties | build forms and columns, validate input, write valid `NodeUpserted` |
| `ekkodale.gaeco.core-access.public.classificationrights` | Property rights per use case, user group and classification | show and enable only what a user may read or write |
| `ekkodale.gaeco.core-access.public.usergroups` | User group id, name and path | map the `groups` claim of a token to group ids |
| `ekkodale.gaeco.core-use-case.public.usecases` | The use cases | let the user pick one, and find the state topics |
| `ekkodale.gaeco.core-ontology.public.ontologies` | Classes, hierarchy, predicates and allowed relations | offer only relations the ontology allows |

## Guidelines

Details: [`Gaeco.Guideline.Contracts`](https://github.com/gaeco-ekkodale/Guideline-Service/blob/main/Packages/Contracts/README.md).

Two kinds of messages on one topic:

| Key | `ce_type` | Body |
|---|---|---|
| `guideline/<guidelineId>` | `GuidelineUpserted` | The header: `GuidelineId`, `Version`, `Name`, `SchemaVersion`, `Domain`, ... |
| `classification/<guidelineId>/<identifier>` | `ClassificationUpserted` | `GuidelineId` and one classification with all its classification properties, each with its full `Property` and `PropertySet`. |

Deleting a guideline writes a tombstone for its header and one for each classification. A
classification that leaves a guideline gets its tombstone.

What an app takes from it:

- **The classification of a node** is the classification's `Identifier`. It is what you write as
  `Classification` in `NodeUpserted`. The router accepts any classification that some guideline
  defines.
- **The keys of `Values`** are the `Identifier` of each classification property's `Property`. The
  router rejects a property that is not assigned to the classification.
- **How to show and check a value:** `Property.StorageType` (`Boolean`, `Character`, `Integer`,
  `Real`, `String`, `Time`, `Date`), `Property.Kind` (`Simple`, `Enum`, `Tree`, `SuperEnum`), the
  enumeration values, bounds and unit, and `IsRequired`, `IsReadonly`, `DefaultValue` and
  `SortNumber` on the classification property. Values are always strings on the wire; the router does
  not check them.
- **The hierarchy** of classifications: `Parent` and `Children`.
- **`ReferencedOnly: true`**: the classification is only reachable as a parent or child of a listed
  one. Treat it like a deleted classification.
- Every element and classification property has a `Status`, `Active` or `Inactive`.
- An unknown enumeration value belongs to a newer contract version; read it like an absent value.

The same classification identifier can be defined by several guidelines. Whether a deleted
classification is still defined elsewhere, or a property still used elsewhere, is a question across
keys: answer it only once you have caught up, against what you hold. A chunk may hold only part of a
publication, so a change you are told about is a fact about its own key only. In
`Gaeco.Guideline.Projection`, ask in `OnCaughtUpAsync`, not per batch (e.g.
`IGuidelineCatalog.IsClassificationDefinedAsync`, or a query over `IGuidelineQueries`), and do
anything destructive that follows from it there.

## Access rights

Details: [`Gaeco.Access.Contracts`](https://github.com/gaeco-ekkodale/Access-Service/blob/main/Packages/Contracts/README.md).

`ClassificationRightsUpserted` on key `<useCaseId>/<userGroupId>/<classification>` lists the
properties a user group may read or write on one classification in one use case:

- `Right` is `Read` or `Write`; `Write` includes `Read`.
- A property without an entry has no right. Leave out an entry without a property identifier or with
  another `Right`: it belongs to a newer contract version.
- Within one message, the strongest right per property counts. An upsert with no right left is a
  delete of its key.
- The classification identifier is the same as on the guideline topic, not scoped to a guideline.

How rights decide:

| Who | Right on a property | Right on a classification |
|---|---|---|
| **A user** in your UI | The strongest right of any of the user's groups in the use case | |
| **A use case** at the router | All its user groups together | Write if it may write any property of it; Read if it may read any |

- The **router** checks the use case: `NodeUpserted` needs Write on the classification and every
  listed property; `RelationUpserted` needs Read on both ends and Write on at least one. The state
  topic of a use case already holds only what the use case may read.
- **Your app** checks the user: show only what the user's groups may read, and let them edit only
  what they may write. Otherwise a user could write through the rights of the whole use case.

A user's groups come from the `groups` claim of their token, as paths (e.g. `/Planners`). The user
group topic (`UserGroupUpserted`: `UserGroupId`, `Name`, `Path`) maps them to the ids the rights use.
`IAccessCatalog` in `Gaeco.Access.Projection` does both: `ResolveUserGroupIdsAsync` and
`GetEffectiveRightsAsync`.

## Use cases

Details: [`Gaeco.UseCase.Contracts`](https://github.com/gaeco-ekkodale/UseCase-Service/blob/main/Packages/Contracts/README.md).

`UseCaseUpserted` on key `<useCaseId>`: `UseCaseId`, `Name`, `Description` (absent if none). A
tombstone (`UseCaseDeleted`) deletes it.

- The use case id names the state topic: `ekkodale.gaeco.graph.public.<useCaseId>.current`.
- It is the `UseCaseId` of every event you write.
- When a use case is deleted, its state topic gets a tombstone for every key and is then deleted,
  and its rights are deleted. Delete what you hold of it.

## Ontologies

Details: [`Gaeco.Ontology.Contracts`](https://github.com/gaeco-ekkodale/Ontology-Service/blob/main/Packages/Contracts/README.md).

`OntologyUpserted` on key `<ontologyId>` is the full state of one ontology:

| Field | What |
|---|---|
| `Name` | The ontology's name; when empty, use the ontology id. |
| `Classes` | `Uri`, `Label`, `SubClassOf` (direct `rdfs:subClassOf`). A class IRI is the identifier of a guideline classification. |
| `Predicates` | `Uri`, `Label`: every `owl:ObjectProperty`, and every `rdf:Property` that is not also an `owl:DatatypeProperty` or `owl:AnnotationProperty`. |
| `Relations` | Per predicate (`PropertyUri`): `Subjects` (domain) and `Objects` (range). Every subject may be related to every object. |

- All ontologies apply together: a hierarchy and the relations that use it can come from different
  ontologies.
- A class or predicate listed twice keeps its first entry, and so does a predicate's relation.
- To offer a relation between two nodes, find the predicates whose `Subjects` contain the subject's
  class and whose `Objects` contain the object's class. `IOntologyCatalog.GetPredicatesBetweenAsync`
  in `Gaeco.Ontology.Projection` does this.
- The router does not check relations against the ontology. Your app does, before it writes.
- No inference: the relations and the hierarchy are as declared.

Next: [UI and platform conventions](05-ui-and-platform-conventions.md).
