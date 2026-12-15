# Copyright (c) 2025 Ekkodale GmbH. All rights reserved.
#
# This file is part of the gaeco platform system.
#
# Use of this file is governed by the terms of the license
# in LICENSE.md at the root of this repository.
# Unauthorized copying, modification, distribution, or use of this file,
# via any medium, is strictly prohibited except as expressly permitted
# under that license.

"""Building blocks of the demo seeds of a local gaeco stack: the core seed (demodata/seed.py) and the
seeds of the apps (<app>/_docker/demo/seed.py, run by the app's start.bat demo).

Standard library only. The Kafka functions import confluent_kafka when they are called, so a seed that
only uses REST needs no requirements.txt.

Configuration comes from the environment:

    KEYCLOAK_BACKEND_URL, KEYCLOAK_REALM            Keycloak, as the containers reach it
    KEYCLOAK_PLUGINHOST_CLIENT_CLIENT_ID            public client of the admin login
    KEYCLOAK_PLUGINHOST_SERVER_CLIENT_ID/_SECRET    client that exchanges the login for audiences
    DEMO_ADMIN_USER, DEMO_ADMIN_PASSWORD            a user of the group Admin (default admin/admin)
    DEMO_USE_CASE                                   name or id of the demo use case (default Demo)
    DEMO_ADMIN_GROUP                                group the rights are for (default Admin)
    DEMO_WAIT_SECONDS                               default bound of every wait (default 600)
    DEMO_KAFKA_LOG_LEVEL                            librdkafka's log level (syslog levels, default 2)
    KAFKA_ADDRESS, KAFKA_TOKEN_ENDPOINT             Kafka and its OAuth token endpoint
    KEYCLOAK_CLIENT_ID, KEYCLOAK_CLIENT_SECRET      the client that logs in to Kafka (the app's own)
    PLATFORMCONFIG_URL, USECASE_URL, ACCESS_URL, INSTANCE_URL   services, default their stack names
"""
import http.client
import json
import os
import time
import uuid
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen

KEYCLOAK = os.environ.get("KEYCLOAK_BACKEND_URL", "").rstrip("/")
REALM = os.environ.get("KEYCLOAK_REALM", "")
PLATFORMCONFIG = os.environ.get("PLATFORMCONFIG_URL", "http://platform-config-server").rstrip("/")
USECASE = os.environ.get("USECASE_URL", "http://use-case-server").rstrip("/")
ACCESS = os.environ.get("ACCESS_URL", "http://access-server").rstrip("/")
INSTANCE = os.environ.get("INSTANCE_URL", "http://instance-server").rstrip("/")

USE_CASE = os.environ.get("DEMO_USE_CASE", "Demo").strip()
ADMIN_GROUP = os.environ.get("DEMO_ADMIN_GROUP", "Admin")
WAIT_SECONDS = int(os.environ.get("DEMO_WAIT_SECONDS", "600"))

USE_CASES_TOPIC = "ekkodale.gaeco.core-use-case.public.usecases"
RIGHTS_TOPIC = "ekkodale.gaeco.core-access.public.classificationrights"

# The building of the core demo graph the apps' demo data builds on.
HQ_BUILDING = "ekkodale Headquarter"
# Node ids of the core demo graph are uuid5 of the node's path in demodata/seed/demo-instances.json.
DEMO_ID_NAMESPACE = uuid.UUID("6f3b0c52-1d0e-4c55-9d0a-6a1f3f4e2b71")
KAFKA_LOG_LEVEL = int(os.environ.get("DEMO_KAFKA_LOG_LEVEL", "2"))
# How often in a row a topic may fail to be read to its end before a wait for it gives up.
UNREADABLE_ATTEMPTS = 3


def log(text=""):
    """Prints a line at once, so the log of a running seed is complete."""
    print(text, flush=True)


def require(*names):
    """Ends the seed with a clear message if one of the environment variables is not set."""
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise SystemExit(f"ERROR: not set: {', '.join(missing)}. Run the seed through start.bat demo or start-all.bat.")


class Unavailable(Exception):
    """The service did not answer: not running, still starting, or the connection dropped."""


# ---------------------------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------------------------
def call(method, url, token=None, body=None, form=None, timeout=60, headers=None):
    """Sends a request with a JSON body or a form; returns (status, parsed JSON or text).
    token is a bearer token, headers are further headers (e.g. {"X-Use-Case": id}). Raises Unavailable
    when the service does not answer."""
    headers = {"Accept": "application/json", **(headers or {})}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    elif form is not None:
        data = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urlopen(Request(url, data=data, headers=headers, method=method), timeout=timeout) as response:
            return response.status, parse(response.read())
    except HTTPError as error:
        return error.code, parse(error.read())
    except (URLError, ConnectionError, TimeoutError, http.client.HTTPException) as error:
        raise Unavailable(f"{url}: {getattr(error, 'reason', error)}") from error


def parse(raw):
    """The bytes of a response as JSON, as text if they are no JSON, None if empty."""
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text) if text else None
    except ValueError:
        return text


def short(answer):
    """An answer cut to 400 characters for a log line."""
    text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
    return text if len(text) <= 400 else text[:400] + " ..."


def send_files(method, url, files, token=None, timeout=900, fields=None, headers=None):
    """Sends multipart/form-data with the files streamed from disk; (status, answer). files is
    [(field name, Path)] or [(field name, Path, content type)] (default application/octet-stream);
    fields are plain form fields, {name: value} or [(name, value)], sent before the files."""
    boundary = f"----gaeco-seed-{uuid.uuid4().hex}"
    parts = []
    for name, value in (fields.items() if isinstance(fields, dict) else fields or []):
        parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode(), None))
    for name, path, *kind in files:
        head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{path.name}\"\r\n"
                f"Content-Type: {kind[0] if kind else 'application/octet-stream'}\r\n\r\n").encode()
        parts.append((head, path))
    tail = f"--{boundary}--\r\n".encode()
    length = sum(len(head) + (path.stat().st_size + 2 if path else 0) for head, path in parts) + len(tail)

    def body():
        for head, path in parts:
            yield head
            if path is None:
                continue
            with open(path, "rb") as file:
                while chunk := file.read(1 << 20):
                    yield chunk
            yield b"\r\n"
        yield tail

    headers = {
        "Accept": "application/json",
        **(headers or {}),
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Content-Length": str(length),
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    target = urlsplit(url)
    connection = http.client.HTTPConnection(target.hostname, target.port or 80, timeout=timeout)
    try:
        connection.request(method, target.path + (f"?{target.query}" if target.query else ""), body=body(), headers=headers)
        response = connection.getresponse()
        return response.status, parse(response.read())
    except (OSError, http.client.HTTPException) as error:
        raise Unavailable(f"{target.scheme}://{target.netloc}: {error}") from error
    finally:
        connection.close()


def wait_until(what, attempt, timeout=None, fatal=True, interval=5):
    """Calls attempt() every interval seconds until it returns something other than None and returns that.
    attempt may return ("wait", reason) to say why it is not ready, or raise Unavailable. Gives up after
    timeout seconds (default DEMO_WAIT_SECONDS): ends the seed, or returns None when not fatal."""
    timeout = timeout or WAIT_SECONDS
    deadline = time.monotonic() + timeout
    last = None
    while True:
        try:
            result = attempt()
            reason = result[1] if isinstance(result, tuple) and result and result[0] == "wait" else None
        except Unavailable as error:
            result, reason = None, f"no answer ({error})"
        if reason is None and result is not None:
            return result
        if reason != last:
            log(f"  Waiting for {what}: {reason or 'not ready'}")
            last = reason
        if time.monotonic() > deadline:
            if not fatal:
                return None
            raise SystemExit(f"ERROR: gave up waiting for {what} after {timeout} s. "
                             "Run the seed again once the stack is up.")
        time.sleep(interval)


def wait_for_http(what, url, timeout=None):
    """Waits until GET url answers 200, e.g. a /health endpoint."""
    def attempt():
        status, _ = call("GET", url, timeout=10)
        return True if status == 200 else ("wait", f"HTTP {status}")
    return wait_until(what, attempt, timeout)


# ---------------------------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------------------------
class Admin:
    """Access tokens of the admin user (DEMO_ADMIN_USER) for the given audiences, renewed when they expire:
    its login at the PluginHost's public client, exchanged by the PluginHost server for a token with the
    audiences, as the PluginHost does for its plugins. An audience is a client id, e.g. core-access,
    core-use-case, core-instance or an app's app-<name>. Admin(...).get() returns the token."""

    AUDIENCES = ["core-platform-config", "core-use-case", "core-access"]

    def __init__(self, audiences=None):
        self.audiences = audiences or self.AUDIENCES
        self.token, self.expires = None, 0.0

    def get(self):
        """A valid access token."""
        if self.token is None or time.monotonic() > self.expires - 30:
            self.token, lifetime = self.fetch()
            self.expires = time.monotonic() + lifetime
        return self.token

    def fetch(self):
        """A new token and its lifetime in seconds."""
        require("KEYCLOAK_BACKEND_URL", "KEYCLOAK_REALM", "KEYCLOAK_PLUGINHOST_CLIENT_CLIENT_ID",
                "KEYCLOAK_PLUGINHOST_SERVER_CLIENT_ID", "KEYCLOAK_PLUGINHOST_SERVER_CLIENT_SECRET")
        token_url = f"{KEYCLOAK}/realms/{REALM}/protocol/openid-connect/token"
        status, answer = call("POST", token_url, form={
            "grant_type": "password",
            "client_id": os.environ["KEYCLOAK_PLUGINHOST_CLIENT_CLIENT_ID"],
            "username": os.environ.get("DEMO_ADMIN_USER", "admin"),
            "password": os.environ.get("DEMO_ADMIN_PASSWORD", "admin"),
        })
        if status != 200:
            raise SystemExit(f"ERROR: the login of the admin user failed (HTTP {status}): {short(answer)}\n"
                             "       Set DEMO_ADMIN_USER and DEMO_ADMIN_PASSWORD to a user of the group Admin.")
        form = [
            ("grant_type", "urn:ietf:params:oauth:grant-type:token-exchange"),
            ("client_id", os.environ["KEYCLOAK_PLUGINHOST_SERVER_CLIENT_ID"]),
            ("client_secret", os.environ["KEYCLOAK_PLUGINHOST_SERVER_CLIENT_SECRET"]),
            ("subject_token", answer["access_token"]),
            ("subject_token_type", "urn:ietf:params:oauth:token-type:access_token"),
            ("requested_token_type", "urn:ietf:params:oauth:token-type:access_token"),
            ("scope", "app-audiences"),
        ] + [("audience", audience) for audience in self.audiences]
        status, exchanged = call("POST", token_url, form=form)
        if status != 200:
            raise SystemExit(f"ERROR: the token exchange of the PluginHost server failed (HTTP {status}): "
                             f"{short(exchanged)}\n       Check KEYCLOAK_PLUGINHOST_SERVER_CLIENT_SECRET and "
                             f"that the audiences {', '.join(self.audiences)} exist.")
        return exchanged["access_token"], float(exchanged.get("expires_in", 60))


# ---------------------------------------------------------------------------------------------
# Use case, group, rights, assignment (admin needs core-use-case, core-access, core-platform-config)
# ---------------------------------------------------------------------------------------------
def find_use_case(admin, name=None):
    """The use case {id, name, ...} with the name or id (default DEMO_USE_CASE), or None."""
    name = (name or USE_CASE).strip()
    status, answer = call("GET", f"{USECASE}/api/usecases", admin.get())
    if status != 200:
        raise SystemExit(f"ERROR: the UseCase Service answered GET /api/usecases with HTTP {status}: {short(answer)}")
    try:
        wanted = str(uuid.UUID(name))
        return next((u for u in answer if u["id"] == wanted), None)
    except ValueError:
        return next((u for u in answer if u["name"].strip().lower() == name.lower()), None)


def use_case_id(admin, name=None, timeout=None):
    """The id of the use case with the name or id (default DEMO_USE_CASE); waits until it exists."""
    name = name or USE_CASE

    def attempt():
        found = find_use_case(admin, name)
        return found["id"] if found else ("wait", "it does not exist yet (the core demo seed creates it)")

    return wait_until(f"the use case '{name}'", attempt, timeout)


def ensure_use_case(admin, name, description=""):
    """(id, created) of the use case with the name; creates it in the UseCase Service when there is none."""
    found = find_use_case(admin, name)
    if found is not None:
        return found["id"], False
    status, answer = call("POST", f"{USECASE}/api/usecases", admin.get(), body={"name": name, "description": description})
    if status in (200, 201):
        return answer["id"], True
    found = find_use_case(admin, name) if status == 409 else None  # created in the meantime
    if found is not None:
        return found["id"], False
    raise SystemExit(f"ERROR: creating the use case '{name}' failed with HTTP {status}: {short(answer)}")


def access_get(admin, path):
    """GET path of the Access Service: the answer, or ("wait", reason) if it is not 200."""
    status, answer = call("GET", f"{ACCESS}{path}", admin.get(), timeout=120)
    if status != 200:
        return "wait", f"GET {path}: HTTP {status} {short(answer)}"
    return answer


def admin_group_id(admin, group=None, timeout=None, fatal=True):
    """The id of the user group (default DEMO_ADMIN_GROUP) in the Access Service; waits until it exists.
    Not fatal: None when it does not appear in time. The Access Service reads the groups from Keycloak
    when it starts and then every hour."""
    group = group or ADMIN_GROUP

    def attempt():
        groups = access_get(admin, "/api/UserGroups")
        if isinstance(groups, tuple):
            return groups
        match = next((g["id"] for g in groups if g["name"].lower() == group.lower()), None)
        return match or ("wait", f"the Access Service knows no group '{group}' yet")

    return wait_until(f"the group {group}", attempt, timeout, fatal=fatal)


def wait_for_use_case_in_access(admin, use_case):
    """Waits until the Access Service has read the use case id from Kafka."""
    def attempt():
        use_cases = access_get(admin, "/api/UseCases")
        if isinstance(use_cases, tuple):
            return use_cases
        return True if any(u["id"] == use_case for u in use_cases) else ("wait", "not in the Access Service yet")

    wait_until("the use case in the Access Service", attempt)


def access_guidelines(admin):
    """{guideline id: name} of the guidelines the Access Service knows."""
    answer = access_get(admin, "/api/Guidelines")
    if isinstance(answer, tuple):
        raise SystemExit(f"ERROR: {answer[1]}")
    return {g["id"]: g["name"] for g in answer}


def guideline_classes(admin, guideline_id):
    """The classes of the guideline [{id, name, code, parent}], as the Access Service holds them."""
    answer = access_get(admin, f"/api/Guidelines/{guideline_id}/classes")
    if isinstance(answer, tuple):
        raise SystemExit(f"ERROR: {answer[1]}")
    return answer


def class_guidelines(admin):
    """{classification: guideline id} over every guideline; a class held by several guidelines belongs to
    the one with the smallest id, as the Access Service takes its rules."""
    owners = {}
    for guideline_id in sorted(access_guidelines(admin)):
        for cls in guideline_classes(admin, guideline_id):
            owners.setdefault(cls["id"], guideline_id)
    return owners


def access_rules(admin, use_case, group_id):
    """The rules of the group in the use case as {(guideline id, classification, property): right};
    classification and property are "" for a guideline or class rule. Orphaned rules are left out."""
    answer = access_get(admin, f"/api/AccessRules/usecase/{use_case}")
    if isinstance(answer, tuple):
        raise SystemExit(f"ERROR: reading the rules failed: {answer[1]}")
    return {(r["guidelineId"], r.get("classificationId") or "", r.get("propertyId") or ""): r["right"]
            for r in answer["rules"] if r["userGroupId"] == group_id and not r.get("isOrphaned")}


def set_rules(admin, use_case, group_id, rules, exact=False):
    """Sets the rules {(guideline id, classification or "", property or ""): right} of the group in the use
    case through PATCH /api/AccessRules, only those that differ; a right None removes the rule. exact also
    removes every other rule of the group in the use case. Returns (rules set, rules removed).
    The Access Service lists a guideline before it has read all of its classes and refuses a rule on a class it
    has not read yet with 400 "The guideline projection holds no ..."; the call is repeated until it takes them."""
    have = access_rules(admin, use_case, group_id)
    changes = {target: right for target, right in rules.items() if have.get(target) != right
               and not (right is None and target not in have)}
    if exact:
        changes.update({target: None for target in have if target not in rules})
    body = [{"guidelineId": g, "classificationId": c or None, "propertyId": p or None, "right": right}
            for (g, c, p), right in sorted(changes.items(), key=lambda item: (item[0], item[1] is None))]
    for start in range(0, len(body), 1000):
        chunk = body[start:start + 1000]

        def attempt():
            status, answer = call("PATCH", f"{ACCESS}/api/AccessRules/usecase/{use_case}/usergroup/{group_id}",
                                  admin.get(), body={"changes": chunk}, timeout=300)
            if status == 400 and "projection holds no" in short(answer):
                return "wait", "it has not read every class of the rules yet"
            if status != 200:
                raise SystemExit(f"ERROR: setting the rules failed with HTTP {status}: {short(answer)}")
            return True

        wait_until("the classes in the Access Service", attempt)
    removed = sum(1 for right in changes.values() if right is None)
    return len(changes) - removed, removed


def import_rights(admin, use_case, rights_file, group=None):
    """Gives the group (default DEMO_ADMIN_GROUP) the rights of a rights file (the format of
    demodata/seed/demo-accessrights.json: {"format": "gaeco.access-rights", "version": 1, "accessRights":
    [{classificationId, propertyId, right}]}) in the use case id, unless it has them all. Waits until the
    Access Service knows the group, the use case and every property first. Sets rules over the others: a
    class rule where the file gives every property of the class the same right, else property rules."""
    group = group or ADMIN_GROUP
    wanted = {}
    for entry in rights_file["accessRights"]:
        wanted.setdefault(entry["classificationId"], {})[entry["propertyId"]] = entry["right"]

    group_id = admin_group_id(admin, group)
    wait_for_use_case_in_access(admin, use_case)
    known = {}

    def classifications_known():
        for classification, properties in wanted.items():
            if classification in known:
                continue
            props = access_get(admin, f"/api/Classifications/classification/{quote(classification, safe='')}/properties")
            if isinstance(props, tuple):
                return props
            missing = set(properties) - {p["id"] for p in props}
            if missing:
                return "wait", f"{len(missing)} properties of {classification} unknown, e.g. {sorted(missing)[0]}"
            known[classification] = {p["id"] for p in props}
        return True

    wait_until("the guideline in the Access Service", classifications_known)

    def missing_rights():
        missing = []
        for classification, properties in wanted.items():
            have = access_get(admin, f"/api/AccessRights/usecase/{use_case}/usergroup/{group_id}"
                                     f"/classification/{quote(classification, safe='')}")
            if isinstance(have, tuple):
                raise SystemExit(f"ERROR: reading the rights failed: {have[1]}")
            rights = {r["guidlineClassificationPropertyId"]: r["right"] for r in have}
            missing += [prop for prop, right in properties.items() if rights.get(prop) != right]
        return missing

    if not missing_rights():
        log(f"  all {sum(map(len, wanted.values()))} rights are there")
        return
    owners = class_guidelines(admin)
    have = access_rules(admin, use_case, group_id)
    rules = {}
    for classification, properties in wanted.items():
        guideline = owners.get(classification)
        if guideline is None:
            raise SystemExit(f"ERROR: no guideline of the Access Service holds {classification}.")
        rights = set(properties.values())
        if len(rights) == 1 and set(properties) >= known[classification]:
            right = rights.pop()
            rules[(guideline, classification, "")] = right
            # A property rule of the class would win over the class rule.
            rules.update({target: None for target in have
                          if target[:2] == (guideline, classification) and target[2] and have[target] != right})
        else:
            rules.update({(guideline, classification, prop): right for prop, right in properties.items()})
    changed, removed = set_rules(admin, use_case, group_id, rules)
    log(f"  set {changed} rules" + (f", removed {removed} narrower ones" if removed else "")
        + f" for {len(wanted)} classes")


def app_clients(admin):
    """{clientId: useCases} of every app client with Kafka access, from GET /api/apps of the PlatformConfig
    Server; useCases is {"all": bool, "useCaseIds": [...], "fixed": bool}."""
    status, overview = call("GET", f"{PLATFORMCONFIG}/api/apps", admin.get())
    if status != 200:
        raise SystemExit(f"ERROR: the PlatformConfig Server answered GET /api/apps with HTTP {status}: {short(overview)}")
    return {client["clientId"]: client["useCases"]
            for package in overview.get("packages", []) for client in package.get("clients", [])
            if client.get("useCases") is not None}


def assign_use_case(admin, client_id, use_case, current=None):
    """Adds the use case id to the use cases of the app client (e.g. app-bcf-maint); keeps the ones it has.
    current is its useCases from app_clients(), read when not given. Returns what happened, as text:
    "has every use case", "has it already", "assigned", or "assigned (...)" while its Kafka rights follow."""
    if current is None:
        current = app_clients(admin).get(client_id) or {"all": False, "useCaseIds": []}
    if current.get("all"):
        return "has every use case"
    ids = current.get("useCaseIds") or []
    if use_case in ids:
        return "has it already"

    def attempt():
        status, answer = call("PUT", f"{PLATFORMCONFIG}/api/apps/clients/{quote(client_id, safe='')}/usecases",
                              admin.get(), body={"all": False, "useCaseIds": ids + [use_case]})
        if status == 400 and "Unknown use case" in short(answer):
            return "wait", "the PlatformConfig Server does not know the use case yet"
        return status, answer

    status, answer = wait_until(f"the assignment of {client_id}", attempt)
    if status != 200:
        raise SystemExit(f"ERROR: assigning the use case to {client_id} failed with HTTP {status}: {short(answer)}")
    return "assigned" + ("" if answer.get("kafkaRightsSet") else " (Kafka rights not set yet; the server sets them later)")


# ---------------------------------------------------------------------------------------------
# Graph (admin needs core-instance)
# ---------------------------------------------------------------------------------------------
def demo_node_id(path):
    """The id of a node of the core demo graph (demodata/seed/demo-instances.json): uuid5 of its path
    there, e.g. "portfolio/buildings/ekkodale Headquarter"."""
    return str(uuid.uuid5(DEMO_ID_NAMESPACE, path))


def demo_building_id(name=HQ_BUILDING):
    """The id of a building of the core demo graph, by default the ekkodale Headquarter."""
    return demo_node_id(f"portfolio/buildings/{name}")


def find_nodes(admin, use_case, text, take=100):
    """The nodes of the use case whose name contains text (case insensitive) or whose id is text, as the
    Instance Service lists them: [{id, name, classificationId, classificationName, ...}], at most take."""
    status, answer = call("GET", f"{INSTANCE}/{use_case}/Instances/graph/search?"
                                 + urlencode({"text": text, "take": take}), admin.get())
    if status != 200:
        return "wait", f"GET /Instances/graph/search: HTTP {status} {short(answer)}"
    return answer.get("instances", [])


def find_node(admin, use_case, name, classification=None, timeout=None):
    """The node of the use case with exactly this name (case insensitive), e.g. the building "ekkodale
    Headquarter"; waits until the Instance Service has it. classification narrows the match: a full IRI, its
    last part (Building) or the classification's name; a match by IRI or last part wins over one by name.
    Of several nodes left, the core demo graph's building of that name (demo_building_id) is taken if it is
    one of them; otherwise the seed ends with the ids of the candidates."""
    def matches(node):
        if node.get("name", "").strip().lower() != name.strip().lower():
            return 0
        if classification is None:
            return 1
        iri = node.get("classificationId", "")
        tail = iri.rstrip("/").replace("#", "/").rsplit("/", 1)[-1]
        if classification in (iri, tail):
            return 2
        return 1 if classification.lower() == node.get("classificationName", "").lower() else 0

    def choose(nodes):
        if len(nodes) == 1:
            return nodes[0]
        chosen = next((n for n in nodes if n["id"] == demo_building_id(name)), None)
        if chosen is None:
            raise SystemExit(f"ERROR: {len(nodes)} nodes are named '{name}'"
                             + (f" ({classification})" if classification else "") + ": "
                             + ", ".join(f"{n['id']} ({n.get('classificationId')})" for n in nodes) + ".")
        return chosen

    def attempt():
        nodes = find_nodes(admin, use_case, name)
        if isinstance(nodes, tuple):
            return nodes
        scored = [(matches(n), n) for n in nodes]
        best = max((score for score, _ in scored), default=0)
        found = [n for score, n in scored if score and score == best]
        return (choose(found) if found else None) or ("wait", "not in the Instance Service yet")

    return wait_until(f"the node '{name}'", attempt, timeout)


# ---------------------------------------------------------------------------------------------
# Kafka (confluent-kafka in the seed's requirements.txt)
# ---------------------------------------------------------------------------------------------
def kafka_login():
    """The confluent-kafka settings of the OAuth login of KEYCLOAK_CLIENT_ID with KEYCLOAK_CLIENT_SECRET,
    the app's own client. librdkafka logs only from DEMO_KAFKA_LOG_LEVEL (syslog levels, default 2:
    critical) and not the broker closing idle connections."""
    require("KAFKA_ADDRESS", "KAFKA_TOKEN_ENDPOINT", "KEYCLOAK_CLIENT_ID", "KEYCLOAK_CLIENT_SECRET")
    return {
        "bootstrap.servers": os.environ["KAFKA_ADDRESS"],
        "security.protocol": "SASL_PLAINTEXT",
        "sasl.mechanism": "OAUTHBEARER",
        "sasl.oauthbearer.method": "oidc",
        "sasl.oauthbearer.client.id": os.environ["KEYCLOAK_CLIENT_ID"],
        "sasl.oauthbearer.client.secret": os.environ["KEYCLOAK_CLIENT_SECRET"],
        "sasl.oauthbearer.token.endpoint.url": os.environ["KAFKA_TOKEN_ENDPOINT"],
        "sasl.oauthbearer.scope": "kafka",
        "log_level": KAFKA_LOG_LEVEL,
        "log.connection.close": False,
    }


def kafka_client_id():
    """The client that logs in to Kafka: KEYCLOAK_CLIENT_ID, e.g. app-bcf-maint."""
    require("KEYCLOAK_CLIENT_ID")
    return os.environ["KEYCLOAK_CLIENT_ID"]


def inbox_topic(client_id=None):
    """The graph inbox of the client: ekkodale.gaeco.graph.inbox.<client id>, e.g. ...inbox.app-demodata."""
    return f"ekkodale.gaeco.graph.inbox.{client_id or kafka_client_id()}"


def state_topic(use_case):
    """The router's state topic of the use case id, where it confirms batches with BatchApplied."""
    return f"ekkodale.gaeco.graph.public.{use_case}.current"


# The errors librdkafka reports through error_cb of the service consumers, e.g. a broker that closes the
# connection; read_topic_state looks at those of its own read.
_KAFKA_ERRORS = []


def service_consumer():
    """A consumer that reads topics from the beginning and never commits (group <client>.loader)."""
    from confluent_kafka import Consumer
    return Consumer({
        **kafka_login(),
        "group.id": f"{kafka_client_id()}.loader",
        "enable.auto.commit": False,
        "enable.partition.eof": True,
        "isolation.level": "read_committed",
        "allow.auto.create.topics": False,
        "error_cb": lambda error: _KAFKA_ERRORS.append(error.str()),
    })


def read_topic_state(consumer, topic, timeout=30, keep=None):
    """Reads a one-partition topic from offset 0 to its end: ({key: (ce_type, value)}, None), or
    (None, reason) when the end is not reached within timeout seconds or the broker reports an error.
    keep(key), if given, says which keys the state holds."""
    from confluent_kafka import OFFSET_BEGINNING, KafkaError, TopicPartition
    del _KAFKA_ERRORS[:]
    consumer.assign([TopicPartition(topic, 0, OFFSET_BEGINNING)])
    state, last, deadline = {}, None, time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            message = consumer.poll(1.0)
            if message is None:
                continue
            error = message.error()
            if error is not None:
                if error.code() == KafkaError._PARTITION_EOF:
                    return state, None
                return None, error.str()
            last = message.offset()
            key = (message.key() or b"").decode()
            if keep is not None and not keep(key):
                continue
            if message.value() is None:
                state.pop(key, None)  # a tombstone
                continue
            ce_type = (dict(message.headers() or []).get("ce_type") or b"").decode()
            state[key] = (ce_type, json.loads(message.value()))
        reached = "nothing read" if last is None else f"read up to offset {last}"
        reported = f"; the client reports: {_KAFKA_ERRORS[-1]}" if _KAFKA_ERRORS else ""
        return None, f"end not reached within {timeout} s, {reached}{reported}"
    finally:
        consumer.unassign()


def not_ready_yet(reason):
    """Whether a failed read of a topic is the client's login or Kafka rights not being there yet,
    which the PlatformConfig Server creates shortly after the client's container started."""
    return any(word in reason.lower() for word in ("auth", "sasl", "token", "not authorized"))


def wait_for_topic(what, topic, check, fallback=None, keep=None):
    """Reads the topic from offset 0 (only the keys keep takes, if given) every 10 s until check(state)
    returns something other than None or ("wait", reason), and returns that; gives up after
    DEMO_WAIT_SECONDS. A topic that cannot be read to its end UNREADABLE_ATTEMPTS times in a row, other
    than for a missing login, does not get better by waiting (e.g. a broken segment the broker drops the
    connection on): then fallback(), if given, returns (value, note) to go on with, or None; without a
    value the seed ends with the reason."""
    consumer = service_consumer()
    deadline, last_hint, failures = time.monotonic() + WAIT_SECONDS, None, 0
    try:
        while True:
            state, reason = read_topic_state(consumer, topic, keep=keep)
            if state is not None:
                failures = 0
                result = check(state)
                if result is not None and not (isinstance(result, tuple) and result and result[0] == "wait"):
                    return result
                hint = result[1] if isinstance(result, tuple) else "not there yet"
            elif not_ready_yet(reason):
                hint = f"{topic} not readable yet ({reason})"
            else:
                failures += 1
                hint = f"{topic} not readable ({reason})"
                if failures >= UNREADABLE_ATTEMPTS:
                    log(f"  {topic} could not be read from offset 0 to its end {failures} times in a row ({reason}).")
                    result = fallback() if fallback else None
                    if result is not None:
                        log(f"  {result[1]}")
                        return result[0]
                    raise SystemExit(
                        f"ERROR: {topic} could not be read from offset 0 to its end {failures} times in a row: "
                        f"{reason}. Waiting does not help. If the broker log shows corrupt or unreadable segments "
                        "(docker logs of the Kafka broker), restart the broker, then run the seed again.")
            if hint != last_hint:
                log(f"  Waiting for {what}: {hint}")
                last_hint = hint
            if time.monotonic() > deadline:
                raise SystemExit(f"ERROR: gave up waiting for {what} after {WAIT_SECONDS} s. Run the seed again.")
            time.sleep(10)
    finally:
        consumer.close()


def writable(state, use_case):
    """The (classification, property) pairs the use case id may write according to the rights topic state."""
    pairs = set()
    for key, (ce_type, body) in state.items():
        parts = key.split("/")
        if ce_type != "ClassificationRightsUpserted" or len(parts) != 3 or parts[0] != use_case:
            continue
        classification = unquote(parts[2])
        pairs.update((classification, p.get("PropertyIdentifier")) for p in body.get("Properties", [])
                     if p.get("Right") == "Write")
    return pairs


def wait_for_rights(use_case, needed, admin=None, group=None):
    """Waits (DEMO_WAIT_SECONDS) until the rights topic lets the use case write every (classification,
    property) of needed: the router rejects a batch with values the use case may not write. With admin
    (audience core-access), a rights topic that stays unreadable is checked against the rights of the group
    (default DEMO_ADMIN_GROUP) in the Access Service instead, as the Access Service publishes them there."""
    needed = set(needed)

    def check(state):
        missing = sorted(prop for _, prop in needed - writable(state, use_case))
        return True if not missing else ("wait", f"the rights of use case {use_case} on {RIGHTS_TOPIC} "
                                                  f"({len(missing)} properties missing, e.g. {missing[0]})")

    def fallback():
        if admin is None:
            return None
        group_id = admin_group_id(admin, group)
        by_class = {}
        for classification, prop in needed:
            by_class.setdefault(classification, set()).add(prop)

        def attempt():
            for classification, props in by_class.items():
                have = access_get(admin, f"/api/AccessRights/usecase/{use_case}/usergroup/{group_id}"
                                         f"/classification/{quote(classification, safe='')}")
                if isinstance(have, tuple):
                    return have
                missing = props - {r["guidlineClassificationPropertyId"] for r in have if r["right"] == "Write"}
                if missing:
                    return "wait", f"{len(missing)} properties of {classification} not writable yet"
            return True

        wait_until(f"the rights of use case {use_case} in the Access Service", attempt)
        return True, "The Access Service has the rights; going on without seeing them on Kafka."

    wait_for_topic(f"the rights of use case {use_case}", RIGHTS_TOPIC, check, fallback,
                   keep=lambda key: key.startswith(f"{use_case}/"))


def create_producer():
    """The transactional producer of the client (transactional id <client>.import, fixed, so it fences a
    crashed earlier run); retries while the client or its inbox does not exist yet."""
    from confluent_kafka import KafkaException, Producer
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        producer = Producer({
            **kafka_login(),
            "transactional.id": f"{kafka_client_id()}.import",
            "transaction.timeout.ms": 900000,
            "allow.auto.create.topics": False,
            "compression.type": "zstd",
        })
        try:
            producer.init_transactions(30)
            return producer
        except KafkaException as exception:
            if time.monotonic() > deadline:
                raise
            log(f"Producer not ready yet ({exception.args[0].str()}), trying again in 10 s.")
            time.sleep(10)


def produce(producer, topic, key, ce_type, body):
    """Sends one event: the body as JSON without its None values, with the CloudEvents headers (ce_type,
    ce_id, ce_source = the client, ce_time)."""
    headers = [
        ("ce_specversion", b"1.0"),
        ("ce_type", ce_type.encode()),
        ("ce_id", str(uuid.uuid4()).encode()),
        ("ce_source", kafka_client_id().encode()),
        ("ce_time", datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z").encode()),
        ("content-type", b"application/json"),
    ]
    value = json.dumps({k: v for k, v in body.items() if v is not None}, ensure_ascii=False).encode()
    while True:
        try:
            producer.produce(topic, key=key.encode(), value=value, headers=headers)
            break
        except BufferError:  # the local queue is full: let it drain
            producer.poll(1)
    producer.poll(0)


def commit(producer, attempts=5):
    """Commits the transaction; retries what Kafka calls retriable, aborts what needs an abort."""
    from confluent_kafka import KafkaException
    for attempt in range(1, attempts + 1):
        try:
            producer.commit_transaction(60)
            return
        except KafkaException as exception:
            error = exception.args[0]
            if error.retriable() and attempt < attempts:
                continue
            if error.txn_requires_abort():
                producer.abort_transaction()
            raise


def send_batch(producer, use_case, source, nodes, relations, mode="Snapshot", topic=None):
    """Writes one batch into the inbox (default the client's) in one transaction and returns its BatchId:
    nodes [(id, classification, {property IRI: value})], then relations [(subject, predicate, object)],
    then BatchCompleted with the mode. A Snapshot states the complete state of the source, so sending it
    again changes nothing. Use fixed node ids (e.g. uuid5 of a name), so every run sends the same ones.
    In mode Changes a node may carry the version it is based on as a fourth element, (id, classification,
    values, version): that changes values of an existing node without claiming it."""
    topic = topic or inbox_topic()
    common = {"UseCaseId": use_case, "Source": source, "BatchId": str(uuid.uuid4())}
    producer.begin_transaction()
    try:
        for node_id, classification, values, *based_on in nodes:  # nodes before the relations that use them
            produce(producer, topic, source, "NodeUpserted",
                    {**common, "NodeId": node_id, "Classification": classification, "Values": values,
                     "BasedOn": based_on[0] if based_on else None})
        for subject, predicate, obj in relations:
            produce(producer, topic, source, "RelationUpserted",
                    {**common, "Subject": subject, "Predicate": predicate, "Object": obj})
        produce(producer, topic, source, "BatchCompleted", {**common, "Mode": mode})
    except Exception:
        producer.abort_transaction()
        raise
    commit(producer)
    return common["BatchId"]


def state_topic_end(use_case):
    """The end offset of the use case's state topic; take it before sending, so only newer messages are read."""
    from confluent_kafka import OFFSET_BEGINNING, Consumer, KafkaException, TopicPartition
    consumer = Consumer({**kafka_login(), "group.id": f"{kafka_client_id()}.loader", "enable.auto.commit": False})
    try:
        return consumer.get_watermark_offsets(TopicPartition(state_topic(use_case), 0), timeout=10)[1]
    except KafkaException:
        return OFFSET_BEGINNING
    finally:
        consumer.close()


def wait_for_applied(use_case, start, accept, timeout):
    """The first BatchApplied on the use case's state topic from offset start on that accept(key, body)
    takes, or None after timeout seconds."""
    from confluent_kafka import Consumer, TopicPartition
    consumer = Consumer({
        **kafka_login(),
        "group.id": f"{kafka_client_id()}.loader",
        "enable.auto.commit": False,
        "isolation.level": "read_committed",
        "allow.auto.create.topics": False,
    })
    try:
        consumer.assign([TopicPartition(state_topic(use_case), 0, start)])
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = consumer.poll(1.0)
            if message is None or message.error() is not None:
                continue
            key = (message.key() or b"").decode()
            if key.startswith("batch/") and message.value() is not None:
                applied = json.loads(message.value())
                if accept(key, applied):
                    return applied
        return None
    finally:
        consumer.close()


def wait_for_batch(use_case, batch_id, start, timeout=120):
    """The router's BatchApplied of the batch, or None: rejected (the plugin Event Router says why) or late."""
    return wait_for_applied(use_case, start, lambda key, applied: key == f"batch/{batch_id}", timeout)
