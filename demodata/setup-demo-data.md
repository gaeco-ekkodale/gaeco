# Loading Demo Data

A small demo graph for a **locally running** gaeco stack: 1 portfolio → 5 buildings with one
address each; three of them with 1–2 floors → 1–2 spaces per floor (21 nodes, 20 relations, IBPDI
classes). The addresses carry coordinates, so the Map-Viewer shows the buildings. Two get their IFC
models through the IFC Importer when that app runs:

- **ekkodale Headquarter** (Wiesbaden): `IFC/models/Buero_Friedrichstrasse_gaeco_2.ifc` (IFC4,
  3 storeys, 9 spaces, walls, doors, furniture), discipline `Architektur`. Internal, not in the
  GitHub release; without it the seed skips the model and its net floor areas.
- **Medical Clinic** (address made up): `IFC/models/Clinic_Architectural.ifc` (discipline
  `Architektur`) and `IFC/models/Clinic_HVAC.ifc` (discipline `Haustechnik`), two IFC2X3 models of
  one two-storey clinic.

For the Excel Importer, [`excel/`](excel/) has two spreadsheets of the Medical Clinic, one with
floors and spaces; they are imported by hand into a use case of its own.

The graph is one; a use case is a view on it. Besides the full use case `Demo`, the seed sets up
three use cases that show the same headquarter with other rights (see [Use cases](#use-cases)).

## Start

`start-gaeco.bat` / `start-gaeco.sh` ask *Start with demo data?*; Gaeco's `start-all.bat` asks
*Load demo data?*. With Y the seed runs after the stack is healthy, before the browser opens. By
hand, from the repository root:

```bash
docker compose --profile demodata run --rm demodata-loader
```

Afterwards: <http://localhost:5000>, `admin` / `admin`, plugin **Instances**, use case `Demo` or one
of the use cases below. Running it again changes nothing.

With N, `start-gaeco.bat` / `start-gaeco.sh` run step 2 only, the upload of the models (without
their ontologies the event router refuses every relation):

```bash
docker compose --profile demodata run --rm demodata-loader python -u seed.py models
```

## Use cases

| Use case | Group / user | Sees | May change | Apps |
|---|---|---|---|---|
| `Demo` | `Admin` / `admin` | everything | everything (Write on every guideline a package uploaded, apps' included) | every app client with Kafka access |
| `Facility Management` | `Facility Management` / `fm@demo.local` | portfolio and building without market value and energy class, address, the whole IFC model without sensors and controllers, IFC file, AAS | IBPDI floors and spaces, `IfcSpace`, maintenance (`blink-maintenance`, `mont-bcf`, IFC maintenance tasks and work orders) | bcfMaint, RoomBooking, AASX, IFClite, Map-Viewer |
| `Energie & ESG` | `Energie und ESG` / `energie@demo.local` | portfolio, building, address, floors, spaces; IFC spaces, storeys, building and distribution elements (no walls, doors, furniture), 223P plants, schematics | energy class of the building, ESG indicators, emissions, meters, `NetFloorArea` of IFC storeys and building, `IfcSensor`, IoT and BACtwin data points | IoT-MQTT, BACtwin, Schema2Graph, IFClite, Map-Viewer |
| `Externe Planung` | `Externe Planung` / `planer@demo.local` | the IFC model without the address of building and site, without maintenance tasks and work orders; of the IBPDI building only name, code and construction year | nothing | IFClite |

The headquarter shows it: `Demo` lists its name, code, construction year, energy class and parking
spaces; `Facility Management` everything but the energy class; `Energie & ESG` all of them, only
the energy class editable; `Externe Planung` name, code and construction year, read-only. The users `fm@demo.local`,
`energie@demo.local` and `planer@demo.local` have the password `gaeco-demo`.

`seed/demo-usecases.json` defines these use cases: name, group, user, apps and the rules of the
Access Service (a guideline rule holds for every class without a nearer rule, a class rule for the
class and the classes below it, a property rule for one property of a class; the nearest wins, the
default is no access). The seed gives the use case's group and the group `Admin` exactly these
rules, so `admin` sees each use case as its group does. Rules on a guideline no package uploaded
(an app that is not installed) are left out, and so are apps that are not installed. The event
router sends a use case every node its groups may read, also nodes written before the rights.

The demo groups and users exist only when the seed can log in as the Keycloak admin
(`DEMO_KEYCLOAK_ADMIN_USER` / `DEMO_KEYCLOAK_ADMIN_PASSWORD`, taken from `KEYCLOAK_ADMIN_USER` /
`KEYCLOAK_ADMIN_PASSWORD`; local dev realm only). The groups are part of the realm import
([`keycloak/gaeco-realm.json`](../keycloak/gaeco-realm.json)), because the Access Service reads the
Keycloak groups only when it starts and then every hour; for a group it does not know yet, the seed
leaves out the group's rules and says so. Run the seed again after that (or after a restart of
`access-server`).

## What the seed does

`seed.py` runs in the container `demodata-loader` (`docker-compose-files/demodata.yml`:
`python:3.12-slim`, installs `confluent-kafka` at the start, needs internet). Each step waits
up to `DEMO_WAIT_SECONDS` (600) and leaves alone what is already there:

1. Waits for Keycloak, the PlatformConfig Server, the UseCase and the Access Service.
2. Uploads the models of every folder in [`models/`](models/) (`PUT /api/apps/model-<folder>/models`)
   and then those of [`apps/`](apps/) (`PUT /api/apps/<packageId>/models`), `gaeco-links` last.
   Unchanged models stay as they are.
3. Creates the use case `DEMO_USE_CASE` (default `Demo`) and the use cases of
   `seed/demo-usecases.json` in the UseCase Service.
4. Creates the groups and users of those use cases in Keycloak and gives the service account of
   `app-aasx` the role `admin` (skipped without the Keycloak admin).
5. Rights, before any data is written. In `Demo` the group `Admin` gets a guideline rule Write on
   every guideline of every package the PlatformConfig Server lists (`GET /api/apps`, the apps'
   models included), once the Access Service knows them; its rules on them that give less are
   removed. So whatever an app writes into `Demo`, also during the IFC import, is accepted. In the
   other use cases the group `Admin` and the use case's group get exactly the rules of the file.
   Rules are set with `PATCH /api/AccessRules/usecase/{useCaseId}/usergroup/{userGroupId}`, only
   those that differ.
6. Assigns `Demo` to `app-demodata`, `core-instance` and every other app client with Kafka access
   the PlatformConfig Server lists, and every other use case to its apps and to `core-instance`,
   which shows only the use cases assigned to it; it adds to their
   assignments and removes nothing. The core services Access, Guideline, Ontology and UseCase read
   no graph and are left out.
7. `load-demo-data.py` waits until the use case and its rights are on Kafka, sends the graph as the
   app `demodata`: one snapshot batch in one Kafka transaction into
   `ekkodale.gaeco.graph.inbox.app-demodata`, then it waits for the router's `BatchApplied` on
   `ekkodale.gaeco.graph.public.<useCaseId>.current`.
8. For every model in `ifcModels` of a building in `seed/demo-instances.json`: if the IFC Importer
   answers (`http://ifc-importer-server`, up to 120 s; not installed or the file a Git LFS pointer:
   the step is skipped, exit 0), it waits until the router lets `Demo` write the IFC classes of the
   models and `mont:IfcFileResource`, waits until the importer lists the building (`GET /projects`,
   it reads buildings from the state topic), then `POST /upload/` and `POST /publish/` under the
   model's discipline, and waits for the `BatchApplied` of the upload. The importer writes the model
   through its own inbox and links it with `links:BuildingHasIfcBuilding`. A building that has an
   upload of the file (`GET /imports`) is left alone.
9. Net floor areas of the headquarter's spaces (`seed/demo-hq-areas.json`, internal and not in the GitHub release, keyed by the IfcSpace's
   name; the model carries no quantities, the values are the footprints of its spaces): the spaces
   of the IfcBuilding linked to the headquarter get `ifc/4.3/prop/NetFloorArea` in `Demo`, as one
   `Changes` batch (source `demo-areas`) with `BasedOn` the node's version, so the values change
   the nodes without claiming them. Spaces that hold the value already are left alone; without the
   IFC model the step is skipped. RoomBooking shows them as room areas.
10. Waits until every use case of the file shows the headquarter and logs its values there.

**Logins.** The REST calls run as the admin user (`DEMO_ADMIN_USER` / `DEMO_ADMIN_PASSWORD`,
default `admin` / `admin`): its login at the public client `core-plugin-host-client`, exchanged by
`core-plugin-host-server` for a token with the audiences `core-platform-config`, `core-use-case`,
`core-access` and `core-instance` (`app-ifc-importer` for the IFC Importer), as the PluginHost does for its
plugins. The model upload and the assignments need no token in local mode. Kafka runs as
`app-demodata`: the container's labels (`app.client`, `app.client.secret`, `app.client.kafka`,
`app.client.inbox`) make the PlatformConfig Server (local mode) create that client, its Kafka rights
and its inbox when the container starts.

| File | What |
|---|---|
| `seed/demo-instances.json` | The demo graph. Keys in capitals are property values (`Name` on a building is `https://ibpdi.org/ontology/2.0/Building/Name`), lower-case keys are the parts below. Node ids are uuid5 of the node's path in the file (`gaeco_demo.demo_node_id`). |
| `seed/demo-usecases.json` | The use cases besides `Demo`: group, user, apps and rules. |
| `seed/demo-accessrights.json` | Access rights import file (format `gaeco.access-rights`, version 1): write rights on the properties the demo graph uses, for setting up a use case by hand. The seed does not need it. |
| `lib/gaeco_demo.py` | The building blocks of `seed.py`, `load-demo-data.py` and the apps' demo seeds (`<app>/_docker/demo/seed.py`, run by the app's `start.bat demo`): admin token, use cases, groups, rules and rights, assignments, nodes, inbox batches, Kafka topics. The contract of an app's demo data: [Demo data of an app](../docs/developer/modules/01-setting-up-an-app.md#demo-data-of-an-app). |

A node removed from `seed/demo-instances.json` disappears on the next run. The rules of writing
into an inbox: [Writing graph data](../docs/developer/modules/02-writing-graph-data.md).

## Troubleshooting

| Message | Cause |
|---|---|
| `Waiting for Keycloak` / `the PlatformConfig Server` … | The stack is not up yet, or the container is not on the network `gaeco-local`. |
| `… are Git LFS pointers, not the files` | Git LFS is missing: install it, then `git lfs pull`. |
| `refused the models … HTTP 404` | The PlatformConfig Server is not in local mode (`Apps__CreateMissingClients` in Development). |
| `the login of the admin user failed` | The user or password differs: set `DEMO_ADMIN_USER` / `DEMO_ADMIN_PASSWORD`. |
| `the token exchange of the PluginHost server failed` | `KEYCLOAK_PLUGINHOST_SERVER_CLIENT_SECRET` does not match the client `core-plugin-host-server`. |
| `Waiting for the guidelines in the Access Service` | A package's guideline has not reached the Access Service yet. |
| `Skipped: the login of the Keycloak admin … failed` | `KEYCLOAK_ADMIN_USER` / `KEYCLOAK_ADMIN_PASSWORD` are not those of this Keycloak's admin console; the demo users are left out. |
| `… group …: left out, the Access Service does not know the group` | The group is new in Keycloak; the Access Service reads groups when it starts and every hour. Run the seed again later. |
| `… not readable yet (… auth …)` or `Producer not ready yet` | The client `app-demodata` or its rights are not created yet; the loader keeps trying. If it stays, check that `app-orchestrator-server` and `platform-config-server` run. |
| `… could not be read from offset 0 to its end 3 times in a row` | The broker cannot serve the topic from the start (on the Windows bind mount, e.g. after a compaction left a broken segment). Waiting does not help: look at the broker's log, restart the broker, run the seed again. |
| `No BatchApplied within 120 s` | The Event Router rejected the batch, e.g. an unknown classification or a use case not assigned to `app-demodata`; the plugin **Event Router** shows the reasons. |
| `Waiting for the guidelines in the Access Service: …IfcFileResource unknown` | The IFC Importer's models (`mont-ifcfile`) are not uploaded; its start or the orchestrator uploads them. |
| `Waiting for the building … in the IFC Importer` | The importer has not read the use case's state topic yet, or `app-ifc-importer` is not assigned the use case (step 6 assigns it when the importer was started before the seed). |
| `No BatchApplied within 600 s` (step 8) | The Event Router rejected the upload; the plugin **Event Router** shows why. Remove the upload in the IFC Importer, then run the seed again. |
| `Waiting for ekkodale Headquarter in '…'` (step 10) | The router has not sent the use case its nodes yet, or the use case's rules give no right on the IBPDI building. |
