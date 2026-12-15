# IFC sample models

Shared IFC models for testing the apps that work on IFC data (RoomBooking, IFC-Importer,
ESG KPI Aggregator, ...). Stored via Git LFS (`*.ifc` in `.gitattributes`) so they live in one
place instead of being copied into every app repository. Run `git lfs pull` after cloning.

| File | Content | Notes |
|---|---|---|
| `Clinic_Architectural.ifc` | Medical Clinic, architecture: 2 storeys (First Floor, Second Floor), roof, footing, spaces, walls, doors, furniture | IFC2X3, Revit Architecture 2011. The demo seed imports it under `Architektur`. |
| `Clinic_HVAC.ifc` | Medical Clinic, HVAC: ducts, fittings, air terminals, equipment of the same building | IFC2X3, Revit MEP 2013. The demo seed imports it under `Haustechnik`, attached to the same building. |

Apps reference these files by path (e.g. `../gaeco-ext/demodata/IFC/models/...`) or download
them in tests; do not commit copies elsewhere.

The Medical Clinic models come from the "Common Building Information Model Files" of the U.S. Army
Corps of Engineers (ERDC-CERL), published free of charge by the National Institute of Building
Sciences / buildingSMART alliance in 2011 (<https://wbdg.org/node/9165>). The
files carry no licence line in their header; one product in the architecture model has the
property `Copyright` "This Model Data is Property of Bradley Corporation". Eric Wischert approved their
publication on 14.12.2026.
