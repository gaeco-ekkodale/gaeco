# Demo spreadsheets

Two spreadsheets for trying the **Excel Importer** app, each with its mapping onto IBPDI 2.0. Both hold
the same building:

| Building | IFC models |
|---|---|
| Medical Clinic (`MC-01`), address made up | `../IFC/models/Clinic_Architectural.ifc`, `../IFC/models/Clinic_HVAC.ifc` |

| Files | Content | Result |
|---|---|---|
| `Demo_Buildings.xlsx`, `Demo_Buildings.mapping` | portfolio, building, address | 3 nodes, 2 relations |
| `Demo_Portfolio.xlsx`, `Demo_Portfolio.mapping` | the same plus floors and spaces (the storeys and spaces of the IFC models, without roofs and openings; one row per space) | 264 nodes, 263 relations |

`Demo_Buildings` is the start for the IFC Importer: import it, then import the IFC models against the
building, and floors, spaces and the rest of the models come from IFC. `Demo_Portfolio` shows a room
list kept in Excel.

## Importing

The demo seed does not import them. By hand:

1. Install the Excel Importer (<https://github.com/gaeco-ekkodale/app-excel-importer>) and, for the IFC
   models, the IFC Importer (<https://github.com/gaeco-ekkodale/app-ifc-importer>).
2. Create a use case of its own in **Use Cases**, assign the apps to it, and give your group Write on the
   IBPDI guideline in **Access Rights** (and on the IFC guideline for the IFC models).
3. In the plugin **Excel Importer**, pick that use case, upload a spreadsheet with its mapping and check
   the result before you import.
4. For `Demo_Buildings`: in the plugin **IFC Importer**, upload the IFC models of the building.

Use a use case other than `Demo`: the seed creates the building there from another source, and the
importer does not attach rows to nodes of other sources, so they would exist twice.
