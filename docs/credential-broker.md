# Credential broker operations

The Cloudflare Worker at `https://r2-credentials.freesense.org/v1/credentials`
exchanges a protected-branch GitHub OIDC identity for a short-lived R2 session.
It binds the organization ID, repository ID, environment, workflow, runner type,
and exact ref: `main` for every 1.x role, `2.0` for the two
[2.0 publisher](#20-publisher) roles. No publishing workflow receives a permanent
R2 key.

Repository variables:

- `R2_ACCOUNT_ID`
- `R2_BUILD_BUCKET` (`freesense-pkg`)
- `R2_DOWNLOAD_BUCKET` (`freesense-downloads`)
- `R2_ENDPOINT`
- `R2_CREDENTIAL_BROKER_URL`
- `R2_CREDENTIAL_BROKER_AUDIENCE`

Environments:

- `broker`: Worker deployment and one smoke object
- `build-coordinator`: immutable generation reservations
- `publish-2.0`: 2.0 packages and installers; accepts the branch `2.0` only and
  needs no secret
- `build`: immutable inputs/artifacts from the reusable build-runner workflow;
  protected-main jobs may use either the GitHub-hosted Development route or the
  dedicated fallback
- `pin`: weekly input mirroring on the build runner
- `channel-publisher`: signed repository/release metadata and immutable public ISOs
- `retention`: daily inventories, exact-key retention, and one small observation record

The organization secret `FREESENSE_PKG_SIGNING_KEY` signs both pkg repository
catalogs and the channel document. Its public key is checked in at
`config/channel-signing-public.pem`; the appliance carries that public key and
the matching pkg fingerprint. Restrict the secret to `freesense-os-base` after
the repository is recreated.

The `broker` environment additionally holds:

- `CLOUDFLARE_BROKER_API_TOKEN`
- `R2_BROKER_PARENT_ACCESS_KEY_ID`
- `R2_BROKER_PARENT_SECRET_ACCESS_KEY`

The parent R2 credential must cover only buckets `freesense-pkg`,
`freesense-downloads` and `freesense-pkg2`. Build-artifact
sessions may list objects so a stage can copy an immutable dependency repository;
other sessions cannot list. The 1.x downloads publishing session can write only
under `v1/releases/`. Retention uses separate read, delete-only, and
state-write-only sessions; no session can both write and delete. No session
grants multipart actions.
1.x published files remain under prefix `v1`; failed partial uploads are safe because
`complete.json` is always last.

The daily retention workflow runs at 04:30 UTC. Its reader sessions can list
and read only the build/input, download-release, and broker-smoke prefixes
needed to construct a reference-aware plan. Stable 1.0.x artifacts are kept
forever. Development retains four completed System and ISO artifacts. Optional
Packages follow the active signed channel and the exact Packages fingerprints
recorded by retained ISOs, together with their transitive inputs. A retained
legacy ISO without that fingerprint protects every Development Packages
repository until it rotates out. Each bucket keeps its newest broker smoke
marker. Incomplete artifacts and unreferenced inputs must be seven days old.

No candidate is deleted on first observation. The exact candidate set must be
seen again at least 20 hours later. Delete-only credentials are then issued
separately for the build and downloads buckets, with Stable, state, and control
paths rejected again by the client and a 5,000-object/50-GiB per-run cap. The
workflow stores only its small confirmation record at
`v1/state/retention.json`.

## 2.0 publisher

All five roles need: ref `refs/heads/2.0` (protected), a GitHub-hosted runner,
environment `publish-2.0`, event `workflow_dispatch`, workflow
`v2-build.yml@refs/heads/2.0`, and a job inside a reusable workflow of the same
commit. `v2-package-writer` and `v2-download-writer` accept only
`v2-publish.yml@refs/heads/2.0`; `v2-optional-writer` accepts only
`v2-publish-optional.yml@refs/heads/2.0`; `v2-system-writer` accepts only
`v2-publish-system.yml@refs/heads/2.0`, so no workflow can use another's role.
`v2-promote-writer` is different: its workflow is dispatched by hand, so it accepts
only `v2-promote.yml@refs/heads/2.0` as the dispatched workflow itself (the file is
its own caller, event `workflow_dispatch`), not a call from `v2-build.yml`. Sessions last 30 minutes and
grant `GetObject`, `HeadObject` and `PutObject` only.

| Role | Bucket | Writable | Response prefix |
|---|---|---|---|
| `v2-package-writer` | `freesense-pkg2` (`pkg2.freesense.org`) | `v2/repositories/` and the object `v2/channels/devel.json` | `v2` |
| `v2-optional-writer` | `freesense-pkg2` (`pkg2.freesense.org`) | `v2/optional/` | `v2` |
| `v2-system-writer` | `freesense-pkg2` (`pkg2.freesense.org`) | `v2/base/`, `v2/system/`, `v2/releases/` and the objects `v2/channels/test.json`, `v2/trust/root.json`, each with `.sig` | `v2` |
| `v2-promote-writer` | `freesense-pkg2` (`pkg2.freesense.org`) | the objects `v2/channels/devel.json` and `v2/channels/devel.json.sig` only | `v2` |
| `v2-download-writer` | `freesense-downloads` | `v2/releases/devel/` | `v2` |
| `v2-mirror-writer` | `freesense-pkg2` (`pkg2.freesense.org`) | `pin/freebsd-16-amd64/sets/`, `pin/freebsd-16-amd64/builder-image/` and the objects `pin/freebsd-16-amd64/current.json`, `index.json`; also `DeleteObjects` | `pin` |

`v2-mirror-writer` belongs to the FreeBSD base pin renewal. It accepts only `v2-pin.yml@refs/heads/2.0` as the dispatched workflow itself
(event `workflow_dispatch`, environment `publish-2.0`; the weekly start is a stub on main that dispatches that file on `2.0`). It is
the only 2.0 role with `DeleteObjects`: the renewal deletes the sets older than the newest three, and only below
`pin/freebsd-16-amd64/sets/` (the script refuses any other key); it cannot reach `v2/`, `v1/` or the downloads bucket.

`v2-farm-stager` lets the 2.0 package farm stage each package the moment poudriere finishes it, so a run that stops loses
nothing. Only the `farm` job of `v2-pin.yml` in `freesense-builder` (main, `workflow_dispatch`, environment `stage-2.0`) gets it,
and only on a self-hosted runner. It is the one 2.0 role a self-hosted runner can hold, so it can do little: `HeadObject`,
`ListObjectsV2` and `PutObject` below `pin/freebsd-16-amd64/staging/`, in `freesense-pkg2`. It cannot delete or replace a
pointer, and nothing a build or a device reads lives there: they read only farms that the GitHub-hosted signing job signed
after checking each staged package against the sum the farm recorded.

### The 2.0 roles from the builder repository

Every `v2-*` role is also issued to `FreeSense-org/freesense-builder` (repository id `1485009300`, subject
`repo:FreeSense-org@297040764/freesense-builder@1485009300:environment:publish-2.0`). From that repository the binding is its
`refs/heads/main` (protected), environment `publish-2.0`, and its own `v2-build.yml` calling `v2-publish*.yml`, or `v2-pin.yml` /
`v2-promote.yml` dispatched directly; the old repository's workflow files and the `2.0` branch do not qualify there, and the
builder repository gets no 1.x role. For freesense-os-base nothing changed: the same roles stay bound to `refs/heads/2.0`. Prefixes
and buckets are the same as in the table (they match `lines/2.0/line.json`: `r2.prefix` `v2`, `r2.pin_prefix`
`pin/freebsd-16-amd64`).

R2 cannot restrict a session to creating objects. The publisher must upload
everything except the replaceable objects (the channel files, `v2/trust/root.json`
and their `.sig` files) with a conditional single-part PUT
(`If-None-Match: *`), so one object is at most 5 GiB minus 5 MiB, and must write
the channel document last. The replaceable objects use a conditional PUT too
(`If-Match` on the ETag that was read, `If-None-Match: *` when new); a file is written
before its `.sig`. Every build run moves the test channel (`v2-system-writer`)
with a signature of the CI signing key; the trust root is replaced only when the
committed one has a higher version and its root signature verified (the root key is
never in CI). The devel channel is moved only by the promotion (`v2-promote-writer`):
the workflow takes the owner's detached signature as an input and verifies it
against the trust root before it writes; it uploads no payload and reads the test
channel and manifests through pkg2, so a session never needs Get on a second
object. `v2-package-writer` is not used by the 2.0 workflows any more and still
lists `devel.json`; remove that entry when the role is retired. The retention
workflow covers `v1/` only: it never removes anything under `v2/` or in
`freesense-pkg2`.

The bucket name comes from the Worker variable `R2_PKG2_BUCKET`. It is optional
on purpose: without it `v2-package-writer` and `v2-optional-writer` answer `503 broker_unavailable`,
while every other role and `/healthz` work as before. The deployment smoke test
does not exercise the 2.0 roles.
