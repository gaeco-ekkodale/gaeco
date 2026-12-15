# 7. Viewers

A viewer shows something for what the user selected in an app: the asset administration shell of a
door, a 3D model around a room, a PDF. The PluginHost shows the viewers next to the app, in the
**viewer bar**, one tab per viewer. App and viewer know each other only through the selection the
PluginHost holds.

## App or viewer: one frontend per container

A UI container provides exactly one frontend: an **app** with a menu entry and a route, or a
**viewer**. An app with a viewer runs two containers, gladly from the same image, one per exposed
module.

| App with a menu entry | Viewer |
|---|---|
| `app.client` | `app.client` |
| `app.mfe.entrypointPath` | `app.mfe.entrypointPath` |
| `app.mfe.exposedModule` | `app.mfe.exposedModule` |
| `app.mfe.displayName`, `app.mfe.route` | `app.mfe.viewer.title` |
| optional `app.mfe.description`, `app.mfe.iconPath` | `app.mfe.viewer.classifications` and/or `app.mfe.viewer.formats` (at least one) |
| | optional `app.mfe.viewer.indicator`, `app.mfe.viewer.keepMounted` |

| Label | Meaning |
|---|---|
| `app.mfe.viewer.title` | The title of the tab. Makes the container a viewer; it then has no `app.mfe.route`. |
| `app.mfe.viewer.classifications` | Comma-separated classification IRIs the viewer shows nodes of. A trailing `*` matches a prefix, e.g. `https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/*`. |
| `app.mfe.viewer.formats` | Comma-separated file formats the viewer shows, e.g. `pdf,ifc`. Lower case, without dot. See [FileViewer](#fileviewer). |
| `app.mfe.viewer.indicator` | `incoming:<relation IRI>` or `outgoing:<relation IRI>`: a node has something for the viewer when such a relation leads to it (incoming) or from it (outgoing). Apps may use it to mark nodes. |
| `app.mfe.viewer.keepMounted` | `"true"`: the viewer follows a new selection itself and stays mounted (e.g. a 3D viewer that only moves the camera). Otherwise it is mounted anew for every node. |

- The plugin id is `app-<slug>/<exposedModule>` (without a leading `./`), e.g. `app-aasx/App` and
  `app-aasx/AasViewer`. Both belong to the client `app-aasx`: one licence, one Keycloak client, and
  each gets a token of it. Two containers with the same client and module are refused.
- A container with both `app.mfe.route` and `app.mfe.viewer.title`, with neither, or a viewer
  without classifications and formats or with a malformed indicator is not a plugin: the PluginHost
  leaves it out with a log line.
- Viewers are not in the menu. The PluginHost knows them from the AppOrchestrator's snapshot; there
  is no `interface.json` and no loader in the app.

### Example: app and viewer from one image

```yaml
services:
  aasx-client:
    image: ${DOCKER_REGISTRY}/aasx-client:${AASX_TAG}
    expose:
      - 80
    labels:
      app.client: "app-aasx"
      app.mfe.displayName: "AASX"
      app.mfe.route: "${MOUNT_ROUTE}"
      app.mfe.entrypointPath: "/assets/remoteEntry.js"
      app.mfe.exposedModule: "App"
      app.mfe.iconPath: "/aasx.svg"

  aasx-viewer:
    image: ${DOCKER_REGISTRY}/aasx-client:${AASX_TAG}   # the same image
    expose:
      - 80
    labels:
      app.client: "app-aasx"                             # the same client
      app.mfe.entrypointPath: "/assets/remoteEntry.js"
      app.mfe.exposedModule: "AasViewer"
      app.mfe.viewer.title: "AAS"
      app.mfe.viewer.classifications: "https://identifier.buildingsmart.org/uri/buildingsmart/ifc/4.3/class/*,https://gaeco.ekkodale.com/ontology/mont#AASResource"
      app.mfe.viewer.indicator: "incoming:https://gaeco.ekkodale.com/ontology/mont#isAbout"
```

The image exposes both modules in its Module Federation config:

```ts
federation({
  name: 'aasx',
  filename: 'assets/remoteEntry.js',
  exposes: { './App': './src/App.tsx', './AasViewer': './src/AasViewer.tsx' },
  shared: { react: { singleton: true }, 'react-dom': { singleton: true },
            'react-router-dom': { singleton: true }, 'react-oidc-context': { singleton: true } },
})
```

A pure format viewer (PDFViewer) declares only formats: `app.mfe.viewer.formats: "pdf"`.

## The props

The PluginHost passes the same props to every app and viewer:

```ts
export type Selection = { nodeId: string; classification?: string; useCaseId?: string }

export type FileRef = { url: string; format?: string; mimeType?: string; title?: string }

export type PluginProps = {
  showSnackbar?: SnackbarContextType
  /** What is selected, shared by the app and the viewers. */
  selection: Selection | null
  /** Changes the selection; showViewers opens the viewer bar, viewer opens it on that viewer. */
  select: (selection: Selection | null, options?: { showViewers?: boolean; viewer?: string }) => void
  /** Shows a file in the viewer for its format (PDF, IFC …). */
  FileViewer: React.ComponentType<{ file: FileRef }>
  /** Opens the viewer bar on a tab with the file; the next file replaces it, null removes it. */
  showFile?: (file: FileRef | null) => void
  /** The viewers the user may open, e.g. to mark nodes that have something for one. */
  viewers?: ViewerInfo[]
}

export type ViewerInfo = {
  id: string                 // app-<slug>/<module>
  title: string
  classifications: string[]
  formats: string[]
  indicator?: { direction: 'incoming' | 'outgoing'; relation: string }
}

/** A format viewer also gets the file. */
export type ViewerProps = PluginProps & { file?: FileRef }
```

The source of these types is the PluginHost, `Client/src/context/PluginProps.tsx`; copy them into
your client.

- **Read the props defensively** (`selection ?? null`, `select?.(…)`, `viewers ?? []`,
  `showFile ? … : …`), so the app also runs standalone and in a PluginHost without viewers.
- **An app** calls `select({ nodeId, classification, useCaseId })` when the user selects a node,
  and `select(…, { showViewers: true })` when the user asks for the viewers (e.g. a button or a
  marked node). It follows `selection` when a viewer or a link changes it.
- **A viewer** shows `selection.nodeId`. When the user clicks an element in it, it calls `select`
  with that node, and the app follows. Without `keepMounted` it may read the selection once.
- `classification` decides which viewers fit. Pass it whenever you know it.

## The selection in the URL

The PluginHost mirrors the selection in the query of the page:
`?node=<id>&classification=<IRI>&useCase=<id>&viewer=<plugin id>`. `viewer` is there while the bar
is open. A link with these parameters opens the same element and viewer; a selection without
`classification` shows only the viewer the link names. Your app's own query parameters stay; do not
use these four names for anything else.

## The viewer bar

- It opens with `select(…, { showViewers: true })` or `select(…, { viewer: '<plugin id>' })` and
  closes with its close button. While it is open it follows the selection.
- Its tabs are the viewers whose classifications match the selection's classification. A viewer that
  no longer fits drops out; without any, the bar says so.
- The PluginHost loads each viewer like an app: token exchange for its client, Module Federation,
  error screen with retry. A viewer reads its token with `useAuth()` and calls its own backend and
  the servers in `app.client.audiences`, see [setting up](01-setting-up-an-app.md#2-register-the-app-with-labels).
- Design: a viewer is plain. No header with the app name; it fills its tab. Host colours and
  buttons as in [UI conventions](05-ui-and-platform-conventions.md).

## A file in the viewer bar

`showFile(file)` shows a file as a tab of the viewer bar instead of in the app, in the viewer for
its format as [FileViewer](#fileviewer) picks it:

```tsx
const DocumentLink = ({ showFile }: PluginProps) => {
  const auth = useAuth()
  const shown = useRef<string | undefined>(undefined)

  // Removed from the bar before the URL is revoked when the app goes.
  useEffect(() => () => {
    if (shown.current) { showFile?.(null); URL.revokeObjectURL(shown.current) }
  }, [showFile])

  const open = async () => {
    const response = await fetch(`${API}/documents/42/content`, { headers: { Authorization: `Bearer ${auth.user?.access_token}` } })
    const blob = await response.blob()
    const url = URL.createObjectURL(blob)
    showFile?.({ url, format: 'pdf', title: 'Datenblatt.pdf' })
    if (shown.current) URL.revokeObjectURL(shown.current)
    shown.current = url
  }

  return <button onClick={open}>Datenblatt</button>
}
```

- The tab is titled `title` and comes before the viewers of the selection. The bar has one file tab:
  the next file replaces it, `null` removes it. A replaced file is never shown again.
- The user closes the tab with its own close button or with the bar's. Another app starts without
  it. Opening a viewer of the selection (its tab, or `select` with `showViewers` or `viewer`) leaves
  the file tab in the bar.
- The tab is not in the URL: a `blob:` URL is valid in this page only.
- **Your app owns the URL.** Revoke a `blob:` URL only after `showFile` has the next file or after
  `showFile(null)`. The host does not tell you when the user closes the tab; the URL then stays
  until you replace it or leave.
- Use `viewers` to decide what goes to the bar: a format no viewer shows ends in the bar's
  **Open in new tab** / **Download**, so download it yourself instead.
- Without `showFile` (standalone, an older PluginHost) show the file in the app with `FileViewer`.

## FileViewer

`FileViewer` shows a file in the viewer for its format:

```tsx
const Document = ({ FileViewer }: PluginProps) => {
  const [file, setFile] = useState<FileRef | null>(null)
  const auth = useAuth()

  useEffect(() => {
    let url: string | undefined
    fetch(`${API}/documents/42/content`, { headers: { Authorization: `Bearer ${auth.user?.access_token}` } })
      .then(response => response.blob())
      .then(blob => {
        url = URL.createObjectURL(blob)
        setFile({ url, mimeType: blob.type, title: 'Datenblatt.pdf' })
      })
    return () => { if (url) URL.revokeObjectURL(url) }
  }, [auth.user?.access_token])

  return file ? <FileViewer file={file} /> : null
}
```

- The format is `format`, else the MIME type, else the extension of `title` or `url`. A `blob:` URL
  has no extension, so pass `format`, `mimeType` or a `title` with extension.
- The viewer is the first one whose `app.mfe.viewer.formats` contains the format. It gets the props
  above and `file`, and renders `file.url`.
- Without a viewer for the format, `FileViewer` offers **Open in new tab** and **Download**.
- **`blob:` URLs:** the app that owns a file fetches it with its own token and passes a `blob:` URL.
  The viewer then needs no rights on the app's server, and the URL is valid in the same page only.
  Revoke it when the file is no longer shown. A plain `https:` URL works too, if the viewer may
  fetch it without a token.

## Check it

1. The snapshot lists your viewer: `GET /api/plugins/my-plugins` of the PluginHost returns it with
   `kind: "viewer"` and your classifications or formats; the PluginHost log names any container it
   left out and why.
2. Select a node of a matching classification in an app and open the viewers: your tab appears.
3. Reload the page: the same node and tab come back from the URL.
