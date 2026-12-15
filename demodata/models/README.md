# Standard models

The guidelines (`*.guideline`) and ontologies (`*.ttl`) a gaeco stack needs before it takes data. Without
the ontologies the event router refuses every relation.

| Folder | Model | Files |
|---|---|---|
| [`ibpdi/`](ibpdi/) | IBPDI Real Estate CDM 2.0 (`https://ibpdi.org/ontology/2.0/`): portfolios, buildings, addresses, floors, spaces | `IBPDI.guideline`, `IBPDI.ttl` |
| [`brick/`](brick/) | Brick Schema 1.3 with the RealEstateCore patches (`https://brickschema.org/schema/Brick#`): equipment, points and locations of building automation | `Brick+patches.guideline`, `Brick+patches.ttl` |
| [`ifc4x3/`](ifc4x3/) | IFC 4.3 (IFC4X3_ADD2): the IFC classes and property sets, the class hierarchy up to `IfcRoot` and the relations derived from IFC | `ifc4_3.guideline` (about 311 MB), `ifc4x3-gaeco-relations.ttl` |
| [`gaeco-links/`](gaeco-links/) | Relations between the models, e.g. `links:BuildingHasIfcBuilding` from `ibpdi:Building` to `ifc:IfcBuilding`; names classes of `ibpdi` and `ifc4x3` | `gaeco.ttl` |

## Uploading

`start-gaeco.bat` / `start-gaeco.sh` upload them after the stack is healthy. By hand, from the repository
root:

```bash
docker compose --profile demodata run --rm demodata-loader python -u seed.py models
```

Each folder goes up in one request, `PUT /api/apps/model-<folder>/models` on the PlatformConfig Server in
local mode, so `model-<folder>` owns its models. `gaeco-links` goes last. Running it again changes nothing.

In a browser: plugin **Platform Config**, the `.ttl` file under *Ontologies*, the `.guideline` file under
*Guidelines*.

The `.guideline` files are Git LFS objects. A clone without Git LFS holds small pointer files instead
(`IBPDI.guideline` should be about 1.4 MB); run `git lfs pull`.
