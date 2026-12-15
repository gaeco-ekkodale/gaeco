# Keycloak clients per app

Every app has a confidential Keycloak client `app-<slug>`, its name and the value of the label
`app.client` on its services. Nobody creates it by hand: the PlatformConfig Server creates the client, its roles
and its Kafka rights when the AppOrchestrator installs the package, and locally when the app's
containers start. See [Building gaeco apps, setting up an app](../modules/01-setting-up-an-app.md#2-register-the-app-with-labels)
and the PlatformConfig's [App registration](https://github.com/gaeco-ekkodale/PlatformConfig/blob/main/docs/developer/06-app-registration.md).

## How a plugin gets its token

The browser logs in once, at the PluginHost shell, with the public client `core-plugin-host-client`. A
plugin never logs in itself:

1. The user opens the plugin. The PluginHost exchanges the user's token for one of the plugin's
   client `app-<slug>` (Keycloak token exchange) and hands it to the plugin; app and viewers of a
   client get tokens of the same client.
2. The token has the audience `app-<slug>` and the clients of the servers the app declares in
   `app.client.audiences`, nothing else (no `account`, no other app). It carries the user's roles of
   exactly these clients in `resource_access.<client>.roles`: for `app-<slug>` `user` for everyone
   who may open the plugin, and the roles the app declares with `app.client.role.<role>`.
3. The plugin calls its own server, or a declared server of another app, with this token. The
   server validates it, accepts it only when `aud` names its own client, and checks the roles.

The plugin does not know its client id; it reads its roles from the token it was handed. Who may
open a plugin is decided by its roles: the PluginHost gives them to the group `Admin`; other groups
and users get them in Keycloak.

The user token of the shell carries in `aud` `core-plugin-host-server`, which Keycloak requires for the
exchange, for every user (an audience mapper on `core-plugin-host-client`), and every `app-<slug>` the user
holds a role of (the licence; the client scope `app-roles` maps the app roles into the shell's scope).
The PluginHost exchanges only for a plugin in that `aud`, otherwise it answers 403. A user without
any app role still logs in and sees no plugin.

## Audience of the app servers

Each app server accepts only tokens of the realm whose `aud` claim names its own client
(`KEYCLOAK_CLIENT_ID`; `Keycloak:Audience` sets another). A token issued for another client of the
realm is refused, even with the right role names.

The exchange asks Keycloak for the plugin's client and the servers the plugin declares
(`app.client.audiences`) as `audience`; Keycloak keeps only these in `aud` and only their roles in
`resource_access`. A declared server comes from the client scope `app-audiences`: one audience
mapper per app client with a backend, an optional scope of `core-plugin-host-server`, which the exchange
requests only for a plugin that declares servers. The PlatformConfig Server adds the mapper when it registers
such a client. The realm export carries the scope with the platform's servers, `core-access`,
`core-event-router`, `core-guideline`, `core-instance`, `core-ontology` and `core-use-case`. See the
PlatformConfig's [App registration](https://github.com/gaeco-ekkodale/PlatformConfig/blob/main/docs/developer/06-app-registration.md#plugin-tokens).

## The server's client id and secret

The client id `app-<slug>` stands fixed in the package's `docker-compose.yml`. The secret is a field
of its env schema (`KEYCLOAK_CLIENT_SECRET`, `secret: true`, `generate: true`), which the compose file
passes to the server and puts into the label `app.client.secret`:

| Where the server runs | The secret comes from |
| --- | --- |
| Deployed by the AppOrchestrator | the AppOrchestrator, which generates it on the first install; the PlatformConfig Server sets it on the client |
| Locally in Docker | `.env` of the app's `_docker` folder |
| From the IDE | `Server/Api/appsettings.Development.json` (top-level keys) |

- `.env.example` holds the fixed dev secret, the same as in `appsettings.Development.json`. It
  works only against the local realm.

## The local realm

The realm export [`keycloak/gaeco-realm.json`](../../../keycloak/gaeco-realm.json) of this repository
carries the clients of the platform services (`core-access`, `core-instance`, `core-use-case`, …) and
of the shell (`core-plugin-host-client`, `core-plugin-host-server`) with fixed dev secrets. When the
AppOrchestrator installs an app, the PlatformConfig Server sets the client's secret to the one in its
label, the generated value of the stack.

A new app needs no entry there. Locally the PlatformConfig Server runs in local mode and creates the clients
the started containers declare and Keycloak lacks, with the secret in their label `app.client.secret`:
the dev secret in the app's `.env`. See
[local development](../modules/01-setting-up-an-app.md#8-local-development).

To ship a client with a dev secret of its own in the realm export, export the realm and commit it:

```bash
# run in the root of this repository
docker compose exec keycloak-server /opt/keycloak/bin/kc.sh export \
  --realm gaeco --file /tmp/gaeco-realm.json
docker compose cp keycloak-server:/tmp/gaeco-realm.json keycloak/gaeco-realm.json
```

Check the diff before committing: an export rewrites generated ids and includes the secrets.

## Standalone development

An app run outside the shell (`npm run dev` with its `StandaloneApp`) does its own OIDC login and
needs a public client with the standard flow. The realm has none for the apps; create one only
for yourself, not in the realm export:

1. Admin console, realm `gaeco`, **Clients → Create client**, type `OpenID Connect`, an id of your
   choice (e.g. `access-dev`).
2. *Client authentication* off, *Standard flow* on.
3. *Valid redirect URIs* the address you serve on, e.g. `http://localhost:5173/*`; *Web origins* `+`.
4. Put the id into the app's `Client/.env` (`VITE_KEYCLOAK_CLIENT_ID`).
5. **Client scopes → `<id>-dedicated` → Configure a new mapper → Audience**, *Included Client
   Audience* `app-<slug>`, *Add to access token* on; one mapper per server the app calls (e.g.
   `core-instance`, `core-ontology` and `core-guideline` for the Instances app).

Such a token is not exchanged. It carries the user's roles of all clients in `resource_access`
(the realm's `roles` scope writes all client roles); the servers accept it only for the audiences
of step 5.
