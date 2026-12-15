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

"""Writes the demo graph (seed/demo-instances.json) into the inbox of the app demodata.

Step 7 of seed.py, which creates the use case DEMO_USE_CASE and its rights before. Waits until
both have reached Kafka, then sends the graph as one snapshot batch in one Kafka transaction and waits
for the router's BatchApplied. Sending it again changes nothing: node ids are derived from the names,
and a snapshot states the complete state. See setup-demo-data.md.
"""
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
from gaeco_demo import (USE_CASE, USE_CASES_TOPIC as USE_CASES, DEMO_ID_NAMESPACE as ID_NAMESPACE,  # noqa: E402
                        create_producer, find_use_case as find_use_case_rest, inbox_topic, kafka_client_id, log,
                        send_batch, state_topic_end, wait_for_batch, wait_for_rights, wait_for_topic,
                        wait_for_use_case_in_access)

SOURCE = "demo"
SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "demo-instances.json")
# Node ids are uuid5 of the node's path in the seed file (ID_NAMESPACE), so every run sends the same ids.

# Child key in the seed file -> (class, relation key, whether the child is the relation's subject).
CHILDREN = {
    "buildings": ("Building", "portfolio->building", False),
    "address": ("Address", "address->building", True),
    "floors": ("Floor", "building->floor", False),
    "spaces": ("Space", "floor->space", False),
}


# ---------------------------------------------------------------------------------------------
# The graph from the seed file
# ---------------------------------------------------------------------------------------------
def load_graph():
    """Nodes (id, classification, values), relations (subject, predicate, object) and the IFC models of
    the buildings (building id, building name, path relative to demodata/, discipline)."""
    with open(SEED, encoding="utf-8") as file:
        spec = json.load(file)
    namespace = spec["namespace"]
    predicates = spec["relations"]
    nodes, relations, ifc_models = [], [], []

    def add(item, cls, path):
        classification = namespace + cls
        node_id = str(uuid.uuid5(ID_NAMESPACE, path))
        values = {f"{classification}/{key}": str(value) for key, value in item.items() if key[:1].isupper()}
        nodes.append((node_id, classification, values))
        for model in item.get("ifcModels", []):
            ifc_models.append((node_id, item.get("Name", path), model["file"], model["discipline"]))
        for key, (child_class, relation, child_is_subject) in CHILDREN.items():
            children = item.get(key)
            if children is None:
                continue
            for index, child in enumerate(children if isinstance(children, list) else [children]):
                child_id = add(child, child_class, f"{path}/{key}/{child.get('Name', index)}")
                pair = (child_id, node_id) if child_is_subject else (node_id, child_id)
                relations.append((pair[0], predicates[relation], pair[1]))
        return node_id

    add(spec["portfolio"], "Portfolio", "portfolio")
    return nodes, relations, ifc_models


# ---------------------------------------------------------------------------------------------
# Reading the service topics
# ---------------------------------------------------------------------------------------------
def find_use_case(state):
    """The id of the use case DEMO_USE_CASE (a name or an id) in the state of the use case topic, or
    ("wait", reason)."""
    found = {key: body.get("Name", "") for key, (ce_type, body) in state.items() if ce_type == "UseCaseUpserted"}
    try:
        wanted = str(uuid.UUID(USE_CASE))
        return wanted if wanted in found else ("wait", "not on the topic yet")
    except ValueError:
        matches = [key for key, name in found.items() if name.strip().lower() == USE_CASE.lower()]
    if len(matches) > 1:
        raise SystemExit(f"ERROR: several use cases are named '{USE_CASE}': {', '.join(matches)}. "
                         "Set DEMO_USE_CASE to one id.")
    return matches[0] if matches else ("wait", "not on the topic yet")


def wait_until_ready(nodes, admin=None):
    """Waits for the use case and its rights on Kafka, as the router reads them; returns the use case id.
    With admin (audiences core-use-case, core-access) a topic that stays unreadable is checked in the
    Access Service, which reads both topics."""
    def fallback():
        found = find_use_case_rest(admin) if admin is not None else None
        if found is None:
            return None
        wait_for_use_case_in_access(admin, found["id"])
        return found["id"], "The Access Service has the use case; going on without seeing it on Kafka."

    use_case_id = wait_for_topic(f"the use case '{USE_CASE}' on {USE_CASES}", USE_CASES, find_use_case, fallback)
    wait_for_rights(use_case_id, {(classification, prop) for _, classification, values in nodes for prop in values}, admin)
    log(f"Use case '{USE_CASE}' ({use_case_id}) may write every demo property.")
    return use_case_id


def main(admin=None):
    nodes, relations, _ = load_graph()
    log(f"Demo graph: {len(nodes)} nodes, {len(relations)} relations, written by {kafka_client_id()} into {inbox_topic()}.")
    use_case_id = wait_until_ready(nodes, admin)
    producer = create_producer()
    start = state_topic_end(use_case_id)
    batch_id = send_batch(producer, use_case_id, SOURCE, nodes, relations)
    log(f"Sent snapshot batch {batch_id}. Waiting for the event router ...")
    applied = wait_for_batch(use_case_id, batch_id, start)
    if applied is None:
        log("No BatchApplied within 120 s. The plugin Event Router shows whether the batch was rejected and why.")
        return 1
    log(f"Applied: {applied.get('Nodes', '?')} nodes, {applied.get('Relations', '?')} relations, "
        f"{applied.get('Conflicts', 0)} open conflicts. Open the plugin Instances, use case '{USE_CASE}'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
