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

All four roles need: ref `refs/heads/2.0` (protected), a GitHub-hosted runner,
environment `publish-2.0`, event `workflow_dispatch`, workflow
`v2-build.yml@refs/heads/2.0`, and a job inside a reusable workflow of the same
commit. `v2-package-writer` and `v2-download-writer` accept only
`v2-publish.yml@refs/heads/2.0`; `v2-optional-writer` accepts only
`v2-publish-optional.yml@refs/heads/2.0`; `v2-system-writer` accepts only
`v2-publish-system.yml@refs/heads/2.0`, so no workflow can use another's role. Sessions last 30 minutes and
grant `GetObject`, `HeadObject` and `PutObject` only.

| Role | Bucket | Writable | Response prefix |
|---|---|---|---|
| `v2-package-writer` | `freesense-pkg2` (`pkg2.freesense.org`) | `v2/repositories/` and the object `v2/channels/devel.json` | `v2` |
| `v2-optional-writer` | `freesense-pkg2` (`pkg2.freesense.org`) | `v2/optional/` | `v2` |
| `v2-system-writer` | `freesense-pkg2` (`pkg2.freesense.org`) | `v2/system/` and the object `v2/channels/devel.json` | `v2` |
| `v2-download-writer` | `freesense-downloads` | `v2/releases/devel/` | `v2` |

R2 cannot restrict a session to creating objects. The publisher must upload
everything except `v2/channels/devel.json` (the Optional publisher writes only
immutable objects) with a conditional single-part PUT
(`If-None-Match: *`), so one object is at most 5 GiB minus 5 MiB, and must write
the channel document last. The retention workflow covers `v1/` only: it never
removes anything under `v2/` or in `freesense-pkg2`.

The bucket name comes from the Worker variable `R2_PKG2_BUCKET`. It is optional
on purpose: without it `v2-package-writer` and `v2-optional-writer` answer `503 broker_unavailable`,
while every other role and `/healthz` work as before. The deployment smoke test
does not exercise the 2.0 roles.
