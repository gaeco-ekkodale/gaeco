#!/usr/bin/env python3
# Copyright (c) 2025 Ekkodale GmbH. All rights reserved.
#
# This file is part of the gaeco platform system.
#
# Use of this file is governed by the terms of the license
# in LICENSE.md at the root of this repository.
# Unauthorized copying, modification, distribution, or use of this file,
# via any medium, is strictly prohibited except as expressly permitted
# under that license.

"""Seeds a running local gaeco stack with the demo, without a step in the browser.

Runs in the container demodata-loader (docker-compose-files/demodata.yml):

    docker compose --profile demodata run --rm demodata-loader

With the argument "models" (python -u seed.py models) it does step 2 only, waiting for the PlatformConfig
Server as long as it does not answer or answers 503; it needs no Kafka and so no confluent-kafka.

1. Waits until Keycloak, the PlatformConfig Server, the UseCase and the Access Service answer.
2. Uploads the models of every folder in models/ (PUT /api/apps/model-<folder>/models), then those of the
   apps in apps/<packageId>/ with the app as owner, as its package does (PUT /api/apps/<packageId>/models),
   gaeco-links last.
3. Creates the use case DEMO_USE_CASE and the use cases of seed/demo-usecases.json, unless they exist.
4. Creates the groups and users of those use cases in Keycloak, and gives app service accounts the roles of
   SERVICE_ACCOUNT_ROLES, if DEMO_KEYCLOAK_ADMIN_USER and DEMO_KEYCLOAK_ADMIN_PASSWORD are set (a local dev
   realm only).
5. Rights, before any data is written: the group Admin gets Write on every guideline uploaded
   (the apps' included) in DEMO_USE_CASE; in every use case of the file the group Admin and the use case's
   group (once the Access Service knows it) get exactly the rules of the file.
6. Assigns DEMO_USE_CASE to app-demodata, core-instance and every other app client with Kafka access, and
   each use case of the file to its apps and to core-instance; existing assignments are kept.
7. Sends the demo graph (load-demo-data.py) and waits for the router's BatchApplied.
8. Imports the IFC models of every demo building with ifcModels through the IFC Importer, if it runs:
   upload and publish each against the building under its discipline, wait for the BatchApplied.
9. Writes the net floor areas of seed/demo-hq-areas.json onto the spaces of the Headquarter's IFC model, as
   changes of those nodes (based on their version), unless they hold the values already.
10. Waits until every use case of the file shows the ekkodale Headquarter.

Each step leaves alone what is already there, so a second run changes nothing. REST calls run as the realm's
admin user: its login at the PluginHost's public client, exchanged by the PluginHost server for a token with
the audiences of the PlatformConfig, UseCase, Access and Instance Service (app-ifc-importer for the IFC Importer), as
the PluginHost does for its plugins.
"""
import importlib.util
import json
import os
import re
import socket
import sys
import uuid
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "lib"))

import gaeco_demo  # noqa: E402
from gaeco_demo import (ACCESS, ADMIN_GROUP, HQ_BUILDING, INSTANCE, KEYCLOAK, PLATFORMCONFIG, REALM, USE_CASE,  # noqa: E402
                        USECASE, Admin, access_get, access_guidelines, access_rules, admin_group_id, app_clients,
                        assign_use_case as assign_client, call, demo_building_id, ensure_use_case, find_use_case, log,
                        require, send_files, set_rules, short, wait_for_http, wait_for_use_case_in_access, wait_until)

MODELS = HERE / "models"
# The models of the apps that run with gaeco-ext, one folder per app named by its packageId.
APP_MODELS = HERE / "apps"
# Names classes of the other models (ibpdi, ifc4x3), so it goes last.
LINKS_MODEL = "gaeco-links"
USE_CASES_FILE = HERE / "seed" / "demo-usecases.json"
HQ_AREAS_FILE = HERE / "seed" / "demo-hq-areas.json"
STEPS = 10

IFC_IMPORTER = os.environ.get("IFC_IMPORTER_URL", "http://ifc-importer-server").rstrip("/")
# How long a started IFC Importer may take to answer before step 8 is skipped.
IFC_IMPORTER_WAIT_SECONDS = 120

IFC_CLASS = "https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/"
IBPDI_BUILDING = "https://ibpdi.org/ontology/2.0/Building"
AGGREGATES = "https://gaeco.ekkodale.com/ontology/aggregates"
# The file reference every IFC upload delivers (the IFC Importer's own guideline).
FILE_RESOURCE_CLASS = "https://gaeco.ekkodale.com/ontology/mont#IfcFileResource"
# IFC4 types the IFC Importer files under their IFC 4.3 replacement.
DEPRECATED_IFC_TYPES = {"IFCWALLSTANDARDCASE": "IFCWALL"}

# Always get the use case: the demo graph's writer and the module that shows it.
REQUIRED_CLIENTS = ["app-demodata", "core-instance"]
# Get every use case of the file as well: the Instance Service shows only the use cases assigned to it.
VIEWER_CLIENTS = {"core-instance"}
# Core services with Kafka access that read no graph: a use case means nothing to them.
NO_GRAPH_CLIENTS = {"core-access", "core-guideline", "core-ontology", "core-use-case"}

# How long step 5 waits for the Access Service to know the group of a use case that step 4 made sure of in
# Keycloak, before it leaves the group out.
GROUP_WAIT_SECONDS = 30


def step(number, title):
    log()
    log(f"[{number}/{STEPS}] {title}")


def showcase():
    """The use cases of seed/demo-usecases.json."""
    return json.loads(USE_CASES_FILE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------
# 1. The stack
# ---------------------------------------------------------------------------------------------
def wait_for_stack():
    step(1, "Waiting for the stack")
    for name, url in [
        ("Keycloak", f"{KEYCLOAK}/realms/{REALM}"),
        ("the PlatformConfig Server", f"{PLATFORMCONFIG}/health"),
        ("the UseCase Service", f"{USECASE}/health"),
        ("the Access Service", f"{ACCESS}/health"),
    ]:
        wait_for_http(name, url)
        log(f"  {name}: up")


# ---------------------------------------------------------------------------------------------
# 2. Models
# ---------------------------------------------------------------------------------------------
def subfolders(root):
    return sorted((folder for folder in (root.iterdir() if root.is_dir() else []) if folder.is_dir()),
                  key=lambda folder: folder.name)


def model_files(folder):
    return sorted((path.relative_to(folder).as_posix(), path) for path in folder.rglob("*")
                  if path.is_file() and path.suffix.lower() in (".ttl", ".guideline"))


def model_folders():
    """[(folder, owner, [(field name, path)])]: the folders of models/ (owner model-<folder>), then those of apps/
    (owner the app's packageId, the folder's name), LINKS_MODEL last."""
    base = [folder for folder in subfolders(MODELS) if folder.name != LINKS_MODEL]
    links = [folder for folder in subfolders(MODELS) if folder.name == LINKS_MODEL]
    return ([(f"models/{folder.name}", f"model-{folder.name}", model_files(folder)) for folder in base]
            + [(f"apps/{folder.name}", folder.name, model_files(folder)) for folder in subfolders(APP_MODELS)]
            + [(f"models/{folder.name}", f"model-{folder.name}", model_files(folder)) for folder in links])


def is_lfs_pointer(path):
    if path.stat().st_size >= 1024:
        return False
    with open(path, "rb") as file:
        return file.read(24).startswith(b"version https://git-lfs")


MODEL_ERRORS = {
    400: "A model did not pass the check.",
    404: "The PlatformConfig Server is not in local mode; it takes local uploads only in Development.",
    409: "A model did not pass the check, e.g. it belongs to another owner.",
    502: "Passing a model on to the Ontology or Guideline Service failed.",
}


def upload_models():
    step(2, f"Uploading the models of {MODELS} and {APP_MODELS}")
    packages = model_folders()
    if not packages:
        raise SystemExit(f"ERROR: no model folder in {MODELS}.")
    pointers = [f"{name}/{field}" for name, _, files in packages for field, path in files if is_lfs_pointer(path)]
    if pointers:
        raise SystemExit("ERROR: these model files are Git LFS pointers, not the files:\n"
                         + "".join(f"         demodata/{pointer}\n" for pointer in pointers)
                         + "       Install Git LFS, then run in the repository: git lfs pull")
    for name, package_id, files in packages:
        if not files:
            log(f"  {name}: no *.ttl or *.guideline file, nothing to upload")
            continue

        def attempt():
            status, answer = send_files("PUT", f"{PLATFORMCONFIG}/api/apps/{quote(package_id, safe='')}/models", files)
            return ("wait", f"HTTP {status}") if status == 503 else (status, answer)

        status, answer = wait_until(f"the upload of {name}", attempt)
        if status != 200:
            raise SystemExit(f"ERROR: the PlatformConfig Server refused the models of {name} with HTTP {status}. "
                             f"{MODEL_ERRORS.get(status, '')}\n{short(answer)}")
        states = [entry.get("status") for entry in answer.get("files", [])]
        archived = answer.get("archived") or []
        log(f"  {name} ({package_id}): {states.count('uploaded')} uploaded, {states.count('unchanged')} unchanged"
            + (f", archived: {', '.join(archived)}" if archived else ""))


# ---------------------------------------------------------------------------------------------
# 3. Use cases
# ---------------------------------------------------------------------------------------------
def is_id(text):
    try:
        uuid.UUID(text)
        return True
    except ValueError:
        return False


def ensure_use_cases(admin, spec):
    """{name: id} of DEMO_USE_CASE and the use cases of the file."""
    step(3, f"Use cases '{USE_CASE}', " + ", ".join(f"'{u['name']}'" for u in spec["useCases"]))
    ids = {}
    found = find_use_case(admin)
    if found is not None:
        ids[USE_CASE] = found["id"]
        log(f"  {USE_CASE}: exists ({found['id']})")
    elif is_id(USE_CASE):
        raise SystemExit(f"ERROR: there is no use case with the id {USE_CASE}; set DEMO_USE_CASE to a name to create one.")
    wanted = [(USE_CASE, "Demo data of gaeco-ext (demodata/seed.py)")] + [(u["name"], u["description"]) for u in spec["useCases"]]
    for name, description in wanted:
        if name in ids:
            continue
        ids[name], created = ensure_use_case(admin, name, description)
        log(f"  {name}: {'created' if created else 'exists'} ({ids[name]})")
    return ids


# ---------------------------------------------------------------------------------------------
# 4. Keycloak groups and users of the use cases
# ---------------------------------------------------------------------------------------------
class RealmAdmin:
    """The Keycloak admin API of the realm, logged in as the master realm's admin (client admin-cli)."""

    def __init__(self, user, password):
        status, answer = call("POST", f"{KEYCLOAK}/realms/master/protocol/openid-connect/token", form={
            "grant_type": "password", "client_id": "admin-cli", "username": user, "password": password})
        self.token = answer["access_token"] if status == 200 else None
        self.status = status
        self.base = f"{KEYCLOAK}/admin/realms/{REALM}"

    def get(self, path):
        status, answer = call("GET", f"{self.base}{path}", self.token)
        if status != 200:
            raise SystemExit(f"ERROR: Keycloak answered GET {path.split('?')[0]} with HTTP {status}: {short(answer)}")
        return answer

    def send(self, method, path, body=None):
        status, answer = call(method, f"{self.base}{path}", self.token, body=body)
        if status not in (200, 201, 204, 409):
            raise SystemExit(f"ERROR: Keycloak answered {method} {path} with HTTP {status}: {short(answer)}")


def ensure_keycloak_users(spec):
    """Whether the groups and users are in Keycloak."""
    step(4, f"Groups and users in the Keycloak realm '{REALM}'")
    user, password = os.environ.get("DEMO_KEYCLOAK_ADMIN_USER"), os.environ.get("DEMO_KEYCLOAK_ADMIN_PASSWORD")
    if not user or not password:
        log("  Skipped: DEMO_KEYCLOAK_ADMIN_USER and DEMO_KEYCLOAK_ADMIN_PASSWORD (the Keycloak admin of a local dev "
            "realm) are not set. The use cases work with the user admin; the demo users are not created.")
        return False
    realm = RealmAdmin(user, password)
    if realm.token is None:
        log(f"  Skipped: the login of the Keycloak admin '{user}' failed (HTTP {realm.status}). Set "
            "DEMO_KEYCLOAK_ADMIN_USER and DEMO_KEYCLOAK_ADMIN_PASSWORD to the admin of this Keycloak.")
        return False
    for use_case in spec["useCases"]:
        group, account = use_case["group"], use_case["user"]

        def group_id():
            return next((g["id"] for g in realm.get("/groups?" + urlencode({"search": group, "exact": "true"}))
                         if g["name"] == group), None)

        def user_id():
            return next((u["id"] for u in realm.get("/users?" + urlencode({"username": account["username"], "exact": "true"}))), None)

        made = []
        if group_id() is None:
            realm.send("POST", "/groups", {"name": group})
            made.append("group")
        if user_id() is None:
            realm.send("POST", "/users", {
                "username": account["username"], "email": account["username"], "emailVerified": True, "enabled": True,
                "firstName": account["firstName"], "lastName": account["lastName"],
                "credentials": [{"type": "password", "value": spec["userPassword"], "temporary": False}]})
            made.append("user")
        gid, uid = group_id(), user_id()
        if gid not in {g["id"] for g in realm.get(f"/users/{uid}/groups")}:
            realm.send("PUT", f"/users/{uid}/groups/{gid}")
            made.append("membership")
        log(f"  {group} / {account['username']}: " + (f"created {', '.join(made)}" if made else "there"))
    ensure_service_account_roles(realm)
    return True


# Roles an app's own service account needs beyond what its labels give it. app-aasx: BaSyx accepts the
# deletion of a removed AAS, done outside any user request, only with the role admin.
SERVICE_ACCOUNT_ROLES = {"app-aasx": ["admin"]}


def ensure_service_account_roles(realm):
    for client_id, roles in SERVICE_ACCOUNT_ROLES.items():
        found = realm.get("/clients?" + urlencode({"clientId": client_id}))
        if not found:
            log(f"  {client_id}: not there (the app does not run), no service account roles")
            continue
        client = found[0]["id"]
        account = realm.get(f"/clients/{client}/service-account-user")["id"]
        path = f"/users/{account}/role-mappings/clients/{client}"
        have = {r["name"] for r in realm.get(path)}
        missing = [realm.get(f"/clients/{client}/roles/{quote(role, safe='')}") for role in roles if role not in have]
        if missing:
            realm.send("POST", path, missing)
        log(f"  {client_id}: service account with role {', '.join(roles)}")


# ---------------------------------------------------------------------------------------------
# 5. Rights
# ---------------------------------------------------------------------------------------------
def uploaded_guidelines(admin):
    """{guideline id: name} of the guidelines of every package the PlatformConfig Server lists, once the
    Access Service knows them all."""
    status, overview = call("GET", f"{PLATFORMCONFIG}/api/apps", admin.get())
    if status != 200:
        raise SystemExit(f"ERROR: the PlatformConfig Server answered GET /api/apps with HTTP {status}: {short(overview)}")
    wanted = {m["modelId"]: m.get("name") or m["path"] for package in overview.get("packages", [])
              for m in package.get("models") or []
              if m.get("kind") == "Guideline" and m.get("uploaded") and not m.get("archived")}

    def attempt():
        known = access_guidelines(admin)
        missing = sorted(name for guideline, name in wanted.items() if guideline not in known)
        return True if not missing else ("wait", f"{len(missing)} guidelines not read yet, e.g. {missing[0]}")

    wait_until("the guidelines in the Access Service", attempt)
    return wanted


def expand(spec, rule, guideline_ids):
    """The rule of the file as {(guideline id, classification, property): right} with the prefixes
    resolved; {} for a guideline no package uploaded."""
    def full(name):
        prefix = next((p for p in spec["prefixes"] if name and name.startswith(p)), None)
        return spec["prefixes"][prefix] + name[len(prefix):] if prefix else (name or "")

    guideline = guideline_ids.get(rule["guideline"])
    if guideline is None:
        return {}
    cls = full(rule.get("class"))
    return {(guideline, cls, full(prop)): rule["right"] for prop in rule.get("properties") or [""]}


def grant_demo(admin, use_case_id, guidelines):
    """Write on every uploaded guideline for the group Admin in DEMO_USE_CASE; rules on them that give less go."""
    group_id = admin_group_id(admin)
    have = access_rules(admin, use_case_id, group_id)
    rules = {(guideline, "", ""): "Write" for guideline in guidelines}
    rules.update({target: None for target, right in have.items()
                  if target[0] in guidelines and right != "Write" and target not in rules})
    added, removed = set_rules(admin, use_case_id, group_id, rules)
    log(f"  {USE_CASE}, group {ADMIN_GROUP}: Write on {len(guidelines)} guidelines"
        + (f" ({added} rules set, {removed} narrower removed)" if added or removed else ", there"))


def grant_showcase(admin, spec, ids, guidelines, in_keycloak):
    """The rules of the file for the group Admin and the use case's group in each use case of the file."""
    names = {name: guideline for guideline, name in guidelines.items()}
    for use_case in spec["useCases"]:
        rules, left_out = {}, set()
        for rule in use_case["rules"]:
            expanded = expand(spec, rule, names)
            rules.update(expanded)
            if not expanded:
                left_out.add(rule["guideline"])
        note = f"; no package has {', '.join(sorted(left_out))}" if left_out else ""
        use_case_id = ids[use_case["name"]]
        wait_for_use_case_in_access(admin, use_case_id)
        for group in (ADMIN_GROUP, use_case["group"]):
            if group == ADMIN_GROUP:
                group_id = admin_group_id(admin)
            else:
                group_id = admin_group_id(admin, group, timeout=GROUP_WAIT_SECONDS if in_keycloak else 1, fatal=False)
            if group_id is None:
                log(f"  {use_case['name']}, group {group}: left out, the Access Service does not know the group. It reads "
                    "the Keycloak groups when it starts and every hour; run the seed again after that."
                    if in_keycloak else f"  {use_case['name']}, group {group}: left out, the group is not in Keycloak.")
                continue
            added, removed = set_rules(admin, use_case_id, group_id, rules, exact=True)
            log(f"  {use_case['name']}, group {group}: {len(rules)} rules"
                + (f" ({added} set, {removed} removed)" if added or removed else ", there") + note)


def grant_rights(admin, spec, ids, in_keycloak):
    step(5, "Rights")
    guidelines = uploaded_guidelines(admin)
    wait_for_use_case_in_access(admin, ids[USE_CASE])
    grant_demo(admin, ids[USE_CASE], guidelines)
    grant_showcase(admin, spec, ids, guidelines, in_keycloak)


# ---------------------------------------------------------------------------------------------
# 6. Use cases of the apps
# ---------------------------------------------------------------------------------------------
def assign_use_cases(admin, spec, ids):
    step(6, "Use cases of the app clients")
    clients = {client_id: use_cases for client_id, use_cases in app_clients(admin).items() if not use_cases.get("fixed")}
    for client_id in REQUIRED_CLIENTS:
        clients.setdefault(client_id, {"all": False, "useCaseIds": []})
    for client_id in sorted(clients):
        if client_id in NO_GRAPH_CLIENTS:
            continue
        current = clients[client_id]
        wanted = [USE_CASE] + [u["name"] for u in spec["useCases"]
                               if client_id in u["apps"] or client_id in VIEWER_CLIENTS]
        if current.get("all"):
            log(f"  {client_id}: has every use case")
            continue
        assigned = []
        for name in wanted:
            result = assign_client(admin, client_id, ids[name], current)
            if result.startswith("assigned"):
                current = {**current, "useCaseIds": (current.get("useCaseIds") or []) + [ids[name]]}
                assigned.append(name + result[len("assigned"):])
        log(f"  {client_id}: " + (f"assigned {'; '.join(assigned)}" if assigned else f"has {', '.join(wanted)}"))
    missing = sorted({app for u in spec["useCases"] for app in u["apps"]} - set(clients))
    if missing:
        log(f"  Not installed, so not assigned: {', '.join(missing)}")


# ---------------------------------------------------------------------------------------------
# 7. Demo graph
# ---------------------------------------------------------------------------------------------
def demo_loader():
    """load-demo-data.py as a module."""
    spec = importlib.util.spec_from_file_location("load_demo_data", HERE / "load-demo-data.py")
    loader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loader)
    return loader


# ---------------------------------------------------------------------------------------------
# 8. IFC models
# ---------------------------------------------------------------------------------------------
def ifc_importer_running():
    """Whether the IFC Importer answers; False at once when its container does not exist."""
    try:
        socket.getaddrinfo(urlsplit(IFC_IMPORTER).hostname, None)
    except socket.gaierror:
        return False

    def attempt():
        status, _ = call("GET", f"{IFC_IMPORTER}/openapi.json", timeout=10)
        return True if status == 200 else ("wait", f"HTTP {status}")

    return wait_until("the IFC Importer", attempt, timeout=IFC_IMPORTER_WAIT_SECONDS, fatal=False) is not None


def ifc_entities(path):
    """The upper-case names of the IFC entities the model's STEP file instantiates."""
    entity = re.compile(rb"#\d+\s*=\s*(IFC[A-Z0-9_]+)\s*\(")
    with open(path, "rb") as file:
        names = {match.group(1).decode() for match in map(entity.match, file) if match}
    return {DEPRECATED_IFC_TYPES.get(name, name) for name in names}


def ifc_properties(admin, paths):
    """The (classification, property) pairs of the file reference and of the IFC classes the models
    instantiate: what the IFC Importer writes for them."""
    entities = set().union(*(ifc_entities(path) for path in paths))

    def classes():
        status, answer = call("GET", f"{ACCESS}/api/Classifications", admin.get(), timeout=120)
        if status != 200:
            return "wait", f"GET /api/Classifications: HTTP {status} {short(answer)}"
        known = {c["id"] for c in answer.get("classifications", [])}
        if FILE_RESOURCE_CLASS not in known:
            return "wait", f"{FILE_RESOURCE_CLASS} unknown (the IFC Importer's guideline)"
        ifc = sorted(c for c in known if c.startswith(IFC_CLASS) and c[len(IFC_CLASS):].upper() in entities)
        return ifc or ("wait", "no IFC class of the models known (the guideline of model-ifc4x3)")

    pairs = set()
    for classification in wait_until("the guidelines in the Access Service", classes) + [FILE_RESOURCE_CLASS]:
        properties = access_get(admin, f"/api/Classifications/classification/{quote(classification, safe='')}/properties")
        if isinstance(properties, tuple):
            raise SystemExit(f"ERROR: reading the properties of {classification} failed: {properties[1]}")
        pairs.update((classification, p["id"]) for p in properties)
    return pairs


def importer_get(importer, path):
    status, answer = call("GET", f"{IFC_IMPORTER}{path}", importer.get())
    if status != 200:
        return "wait", f"GET {path.split('?')[0]}: HTTP {status} {short(answer)}"
    return answer


def import_ifc_model(importer, use_case_id, building_id, name, path, trade):
    """Uploads and publishes the model against the building under the discipline (tab of the IFC Importer),
    unless the building has an upload of the file."""
    def building():
        projects = importer_get(importer, "/projects")
        if isinstance(projects, tuple):
            return projects
        match = next((p for p in projects if p["building_node_id"] == building_id and p["use_case_id"] == use_case_id), None)
        return match or ("wait", "not read from the state topic yet")

    project = wait_until(f"the building '{name}' in the IFC Importer", building)

    def uploads():
        listed = importer_get(importer, "/imports?" + urlencode({"use_case_id": use_case_id, "building_node_id": building_id}))
        if isinstance(listed, tuple):
            raise SystemExit(f"ERROR: the IFC Importer did not list the uploads: {listed[1]}")
        return [upload for upload in listed if upload["file_name"] == path.name]

    existing = uploads()
    if existing:
        status, count = call("GET", f"{IFC_IMPORTER}/imports/{existing[0]['id']}/nodes", importer.get())
        log(f"  {name}: {path.name} is imported already" + (f" ({count} nodes)" if status == 200 else ""))
        return 0

    start = gaeco_demo.state_topic_end(use_case_id)
    query = urlencode({"project_code": project["project_code"], "client_id": "demodata", "use_case_id": use_case_id,
                       "building_node_id": building_id, "trade": trade})
    log(f"  {name}: uploading {path.name} ({path.stat().st_size // 1024} KB, {trade})")
    status, answer = send_files("POST", f"{IFC_IMPORTER}/upload/?{query}", [("file", path)], importer.get())
    if status != 200:
        raise SystemExit(f"ERROR: the IFC Importer refused the upload with HTTP {status}: {short(answer)}")
    filename = answer["filename"]

    def publish():
        status, answer = call("POST", f"{IFC_IMPORTER}/publish/?" + urlencode({"filename": filename, "client_id": "demodata"}),
                              importer.get(), timeout=1800)
        reason = short(answer)
        if status == 503 or (status == 409 and ("still being read" in reason or "consumed yet" in reason)):
            return "wait", reason  # guidelines, ontologies or rights not read yet
        return status, answer

    log(f"  {name}: publishing {filename}")
    status, answer = wait_until("the publish in the IFC Importer", publish)
    if status != 200:
        raise SystemExit(f"ERROR: the IFC Importer refused the publish with HTTP {status}: {short(answer)}")
    published = uploads()
    if not published:
        raise SystemExit(f"ERROR: the IFC Importer published {filename} but lists no upload of it.")
    upload_id = published[0]["id"]
    log(f"  {name}: published as upload {upload_id}. Waiting for the event router ...")
    # The importer writes an upload as one snapshot batch with the upload's id as its Source.
    applied = gaeco_demo.wait_for_applied(use_case_id, start,
                                          lambda key, body: body.get("Source", "").endswith(f"/{upload_id}"), timeout=600)
    if applied is None:
        log("  No BatchApplied within 600 s. The plugin Event Router shows whether the batch was rejected and why.")
        return 1
    log(f"  Applied: {applied.get('Nodes', '?')} nodes, {applied.get('Relations', '?')} relations, "
        f"{applied.get('Conflicts', 0)} open conflicts.")
    return 0


def import_ifc_models(admin, loader, use_case_id):
    step(8, "IFC models of the demo buildings")
    usable = []
    for building_id, name, relative, trade in loader.load_graph()[2]:
        path = HERE / relative
        if not path.is_file():
            log(f"  {name}: skipped, demodata/{relative} does not exist.")
        elif is_lfs_pointer(path):
            log(f"  {name}: skipped, demodata/{relative} is a Git LFS pointer, not the file. "
                "Install Git LFS, then run in the repository: git lfs pull")
        else:
            usable.append((building_id, name, path, trade))
    if not usable:
        return 0
    if not ifc_importer_running():
        log(f"  Skipped: the IFC Importer ({IFC_IMPORTER}) does not run. Start it, then run the seed again.")
        return 0

    needed = ifc_properties(admin, [path for _, _, path, _ in usable])
    gaeco_demo.wait_for_rights(use_case_id, needed, admin)
    log(f"  The router lets '{USE_CASE}' write the {len(needed)} properties of the models' classes.")

    importer = Admin(["app-ifc-importer"])
    return max(import_ifc_model(importer, use_case_id, building_id, name, path, trade)
               for building_id, name, path, trade in usable)


# ---------------------------------------------------------------------------------------------
# 9. Net floor areas of the headquarter's spaces
# ---------------------------------------------------------------------------------------------
def neighbourhood(admin, use_case_id, node_id):
    """({id: node}, [relation]) of the node and its direct neighbours in the Instance Service."""
    status, answer = call("GET", f"{INSTANCE}/{use_case_id}/Instances/{node_id}/neighbourhood?limit=2000", admin.get())
    if status != 200:
        return "wait", f"neighbourhood of {node_id}: HTTP {status} {short(answer)}"
    return {n["id"]: n for n in answer["instances"]}, answer["relations"]


def aggregated(admin, use_case_id, parent, classification):
    """The nodes of the class the parent aggregates, as the Instance Service lists them."""
    found = neighbourhood(admin, use_case_id, parent)
    if found[0] == "wait":
        raise SystemExit(f"ERROR: the Instance Service did not answer the {found[1]}")
    nodes, relations = found
    return [nodes[r["objectId"]] for r in relations if r["subjectId"] == parent and r["predicateUri"] == AGGREGATES
            and nodes.get(r["objectId"], {}).get("classificationId") == classification]


def hq_spaces(admin, use_case_id, building):
    """The IfcSpace nodes of the IFC model linked to the building, or None while the model is not there."""
    def ifc_building():
        found = neighbourhood(admin, use_case_id, building)
        if found[0] == "wait":
            return found
        nodes, relations = found
        linked = [r["objectId"] for r in relations if r["subjectId"] == building
                  and nodes.get(r["objectId"], {}).get("classificationId") == IFC_CLASS + "IfcBuilding"]
        return linked[0] if linked else ("wait", "no IfcBuilding linked yet")

    ifc = wait_until(f"the IFC model of {HQ_BUILDING} in the Instance Service", ifc_building, timeout=120, fatal=False)
    if ifc is None:
        return None
    return [space for storey in aggregated(admin, use_case_id, ifc, IFC_CLASS + "IfcBuildingStorey")
            for space in aggregated(admin, use_case_id, storey["id"], IFC_CLASS + "IfcSpace")]


def current_value(admin, use_case_id, node_id, prop):
    status, node = call("GET", f"{INSTANCE}/{use_case_id}/Instances/{node_id}", admin.get())
    if status != 200:
        raise SystemExit(f"ERROR: the Instance Service answered GET /Instances/{node_id} with HTTP {status}: {short(node)}")
    return next((p.get("value") for p in node.get("properties", []) if p.get("id") == prop), None)


def write_hq_areas(admin, use_case_id):
    if not HQ_AREAS_FILE.exists():
        step(9, f"Net floor areas of the spaces of {HQ_BUILDING}")
        log(f"  Skipped: {HQ_AREAS_FILE.name} is not part of this repository.")
        return 0
    spec = json.loads(HQ_AREAS_FILE.read_text(encoding="utf-8"))
    prop, wanted = spec["property"], spec["spaces"]
    step(9, f"Net floor areas of the spaces of {HQ_BUILDING}")
    space_class = IFC_CLASS + "IfcSpace"
    properties = access_get(admin, f"/api/Classifications/classification/{quote(space_class, safe='')}/properties")
    if isinstance(properties, tuple) or prop not in {p["id"] for p in properties}:
        log(f"  Skipped: no guideline gives IfcSpace the property {prop}.")
        return 0
    spaces = hq_spaces(admin, use_case_id, demo_building_id())
    if spaces is None:
        log(f"  Skipped: {HQ_BUILDING} has no IFC model in '{USE_CASE}' (step 8 did not import it).")
        return 0
    by_name = {space["name"]: space for space in spaces}
    unknown = sorted(set(wanted) - set(by_name))
    if unknown:
        log(f"  The model has no space named {', '.join(unknown)}; left out.")
    changes = [(by_name[name]["id"], space_class, {prop: value}, by_name[name]["version"])
               for name, value in wanted.items()
               if name in by_name and current_value(admin, use_case_id, by_name[name]["id"], prop) != value]
    if not changes:
        log(f"  {len(wanted) - len(unknown)} spaces hold their areas already.")
        return 0
    gaeco_demo.wait_for_rights(use_case_id, {(space_class, prop)}, admin)
    producer = gaeco_demo.create_producer()
    start = gaeco_demo.state_topic_end(use_case_id)
    batch_id = gaeco_demo.send_batch(producer, use_case_id, spec["source"], changes, [], mode="Changes")
    log(f"  Sent the areas of {len(changes)} spaces as batch {batch_id}. Waiting for the event router ...")
    applied = gaeco_demo.wait_for_batch(use_case_id, batch_id, start)
    if applied is None:
        log("  No BatchApplied within 120 s. The plugin Event Router shows whether the batch was rejected and why.")
        return 1
    total = sum(float(value) for name, value in wanted.items() if name in by_name)
    log(f"  Applied: {len(changes)} spaces, {total:.2f} m2 in all, {applied.get('Conflicts', 0)} open conflicts.")
    return 0


# ---------------------------------------------------------------------------------------------
# 10. The headquarter in the use cases of the file
# ---------------------------------------------------------------------------------------------
def check_use_cases(admin, spec, ids):
    step(10, f"{HQ_BUILDING} in the use cases")
    building = demo_building_id()
    for use_case in spec["useCases"]:
        use_case_id = ids[use_case["name"]]

        def shown():
            status, node = call("GET", f"{INSTANCE}/{use_case_id}/Instances/{building}", admin.get())
            return node if status == 200 else ("wait", f"HTTP {status}, the event router has not sent it there yet")

        node = wait_until(f"{HQ_BUILDING} in '{use_case['name']}'", shown)
        values = sorted(p["name"] for p in node.get("properties", []) if p.get("value"))
        log(f"  {use_case['name']}: {HQ_BUILDING} with {', '.join(values) or 'no values'}")


def main():
    if sys.argv[1:] == ["models"]:
        upload_models()
        return 0
    require("KEYCLOAK_BACKEND_URL", "KEYCLOAK_REALM")
    log(f"gaeco demo seed: use case '{USE_CASE}' and the showcase use cases, models from {MODELS}")
    spec = showcase()
    wait_for_stack()
    upload_models()
    admin = Admin(Admin.AUDIENCES + ["core-instance"])
    ids = ensure_use_cases(admin, spec)
    in_keycloak = ensure_keycloak_users(spec)
    grant_rights(admin, spec, ids, in_keycloak)
    assign_use_cases(admin, spec, ids)
    loader = demo_loader()
    step(7, "Demo graph")
    result = loader.main(admin)
    if result == 0:
        result = import_ifc_models(admin, loader, ids[USE_CASE])
    if result == 0:
        result = write_hq_areas(admin, ids[USE_CASE])
    if result == 0:
        check_use_cases(admin, spec, ids)
        log()
        log(f"Demo seeded. Open http://localhost:5000, plugin Instances, use case '{USE_CASE}' or one of "
            + ", ".join(f"'{u['name']}'" for u in spec["useCases"]) + ".")
    return result


if __name__ == "__main__":
    sys.exit(main())
