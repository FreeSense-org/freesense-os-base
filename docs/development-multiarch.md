# Development multiarch implementation status

The resumable unified pipeline is implemented behind rollout gates. It is not
the active Development publisher until its publication-disabled native canary
passes. Stable keeps its existing workflow, schemas, and checked release locks.

## Implemented locally

`development-multiarch.yml` freezes source revisions, probes the pinned native
ARM worker, selects its executor before generation reservation, and invokes
immutable System, Optional Packages and release subworkflows for both targets.
System has one core job and eight dependency/cost-aware package shards per target.
Optional Packages has eight shards per target. Each component has an authoritative
finalizer. Shards are divided into cumulative three-hour batches whose immutable
checkpoint identity binds architecture, pin, component, policy, shard count,
shard, batch, and previous qualified repository. Unknown timings receive a
conservative estimate instead of being treated as free work.
The Optional fingerprint remains independent of System-only source changes.

Each 14-day pin evaluates the same bounded ports-candidate window against both
signed FreeBSD catalogues. It selects the highest minimum accepted count, then
the highest combined count, then the newest commit. The final pin records
accepted and rejected counts and reasons for both architectures and refers to
separate content-addressed binary seeds.

The official signed seed is Tier 1. When the pin is unchanged, Tier 2 may import
packages from the previous signed architecture-qualified FreeSense repository.
Reuse requires exact ABI, OSVERSION, origin/version, options, recursive
dependency provenance, port and patch content, relevant Mk content, make
configuration, and architecture policy. Patched, kernel-sensitive,
changed, or transitively affected packages rebuild. The final Poudriere pass
remains authoritative.

`state/development-cycle.json` is the CAS-protected frozen-cycle resume point.
Reruns resume it before considering newer source heads. Immutable component
markers and cumulative checkpoints preserve completed AMD64 work and completed
ARM64 batches.

The native ARM probe needs KVM, sufficient memory and disk, QEMU, AAVMF and a
successful pinned-image boot. A failed probe selects `github-amd64` with the
cross-qemu-user executor, not the dedicated host: `select_arm_host` returns
`dedicated` only for a dispatch that explicitly forces it. A later native build
failure fails the run. Executor and worker identities are
included in component fingerprints and target-qualified checkpoints.

The v4 pin validator requires both native worker images/tool bundles, both jail
archives, verified signed catalogues, and compatible official binary seeds.
Seeds cover System and Optional requirements together and require official Rust
for both targets. The collector rejects unaudited make.conf assignments, and the
selector excludes overlays, custom patches and kernel-sensitive packages.
The v4 pin orchestrator in `pin.yml` resolves common source revisions, runs `pin-target.yml` in parallel on native amd64 and native ARM64 runners, downloads target reports, verifies identical revision and builddate, checks mirrored R2 inputs, assembles the pin via `assemble_multiarch_pin.py`, updates `config/freebsd-16.json` only when both targets pass, and opens or updates the automated pin pull request without force-pushing shared history.

That pin carries no frozen mirror, so `pin-mirrors.yml` follows it daily at 06:30 UTC: for each
architecture without a pinned mirror it dispatches `observe.yml`, then `mirror.yml` (dispatched,
not called, because the broker issues `mirror-writer` only to a directly dispatched `mirror.yml`),
records each plan object, fingerprint and ports commit with `scripts/pin_mirrors.py`, and opens the
`automation/freebsd-mirror` pull request with auto-merge. With every mirror pinned it exits at once.

The pin, mirror and source-archive pull requests are opened with the token of a GitHub App, because
GitHub holds the CI of pull requests opened with the workflow token until a person approves it. The
App needs only Contents and Pull requests (read and write) and is installed on this repository alone.
Its client ID is the repository variable `AUTOMATION_APP_CLIENT_ID`; its key is the secret
`AUTOMATION_APP_PRIVATE_KEY` in the `pin` environment. Without them those jobs fail at the token step.

Development and Stable do not share a plan. A plan lists the ports the FreeSense sources build, and
those differ by branch: `main` carries packages and overlays that `RELENG_1_1` does not (and the other
way round), so a Development plan names ports Stable cannot build and misses Stable's overlays. The
pin therefore holds the Development mirror under `targets.<arch>.mirror` and the Stable train's under
`targets.<arch>.train_mirrors."<train>"`. `pin-mirrors.yml` cuts both: it evaluates the Stable train
from `RELENG_<train>` (`observe.yml` input `train=stable`), and `plan.py` hands a build the mirror of
its own package train, falling back to the Development one when the train has none. Retention keeps
four mirrors per architecture (two per train).

Delta finalizers discard conflicting package variants from their disposable
seed, remembering discarded identities across later shards. Poudriere then runs
the complete root list. The final repository merge remains strict; this repair
path still requires a native injected-incompatibility canary.

The final canary verifier checks both release documents against the reserved
pair generation, every required image, component/pin bindings and upstream
provenance. It independently verifies final catalogue signatures with the frozen
key, checks the combined dependency closure, and checks reused package bytes
against both provenance SHA-256 and signed catalogue checksums. It also checks
recorded job durations and standard-runner concurrency. Pi images retain their
structural-only verification label. Reused images can retain their original
build generation while the release documents identify the shared pair generation.

Publication has two stages in every run:

- **Devices, every run.** `verify_repositories` runs the canary with
  `--repositories-only` (component markers, provenance, signed catalogues,
  reused package bytes, closure, job timings, pair reservation). Each
  architecture then commits only its signed repository manifest
  (`fsbuild multiarch commit-repositories`, plus the legacy
  `repos.manifest.json` for AMD64) and marks the cycle published. A cycle is
  published once devices have the pair; its `artifacts` field only records
  whether images were released too.
- **Images and the website, when the FreeBSD pin changed.** `images_due`
  (`scripts/images_due.py`) compares the pin of the live
  `releases/devel.<arch>.json` with this run's pair; on a pin rollover or
  mirror re-cut, or with dispatch input `images: force`, `release_*` build the
  images from this run's pair, `verify_pair` runs the full canary, and
  `publish_images_*` publish downloads and release documents. A failed image
  stage leaves images due, so the next run retries. `images: skip` suppresses
  them.

When images are released, each architecture publishes immutable downloads and
then its qualified release document, with the signed repository manifest (by
then already live and unchanged) last as its commit point. CAS rejects rollback and conflicting same-generation bytes, so
AMD64 may advance while ARM64 remains at its previous qualified release.
`fsbuild multiarch prepare` still validates the eventual pair and creates the
signed `freesense.multiarch-release/v1` completion document. The downstream
`development-multiarch-publish.yml` runs only for runs that released images
(they upload `multiarch-authoritative-completion`) and only for the complete pair, verifies
both qualified publications, commits `releases/devel.multiarch.json`, and then
refreshes the legacy AMD64 aliases through monotonic CAS operations. Retention
protects qualified releases plus incomplete-cycle component and checkpoint
namespaces.

## Rollout boundaries

- The daily 01:00 UTC schedule is gated by
  `MULTIARCH_DEVELOPMENT_ENABLED == 'true'`. Its current code is still a
  publication-disabled canary. Do not enable the variable as a production cutover.
- The existing System schedule and legacy workflow chains remain active in code.
  The cutover must disable those Development entry points to prevent duplicate
  work. Stable must remain unchanged.
- Manual dispatch starts a full canary with an optional forced dedicated ARM
  executor. It requires explicit build authorization. One canary has been
  dispatched: run 34768301382, described below.
- The broker adds an input-reader role for the probe and permits protected
  multiarch component calls. Its matching broker change must be deployed before
  a canary can acquire credentials. Nested builders receive no channel-write role.
- Pull requests run local-equivalent Python, Go, broker, Actionlint and shell
  checks. A merge to main runs CI; it does not by itself activate the new schedule.
  Existing scheduled planning will consume changed build recipes as applicable.

## The first canary: run 34768301382

Dispatched 2026-09-13 at commit `0e7dadc`, publication disabled. It ran 5h33m and
failed on both architectures, in two unrelated places. Everything before those
two points worked, including the pin, the frozen mirror, the shard checkpoints,
the delta build and the repository signature.

**AMD64 — fixed, not yet retested.** All nine System jobs passed; `core` took
1h31m and the eight shards 13-21m. `finalize` completed Poudriere, the closure
check and `repository-sign`, then failed in `record_upstream_provenance`, which
called `load_binary_seed`. That function asserts the seed carries `lang/rust`,
which an amd64 seed need not. `cad66cc` takes upstream provenance from the
mirror instead and is the fix; it merged after the run and has not been
exercised.

**ARM64 — emulated, and one shard exhausted the watchdog.** The capability probe
reported `kvm: false` with memory, disk, QEMU and firmware all satisfied:
GitHub's `ubuntu-24.04-arm` hosted runners do not expose `/dev/kvm`, so there is
no native ARM execution path on hosted infrastructure and `arm64_capability.py`
correctly demoted the target to `amd64-cross-qemu-user`. Eight of nine jobs still
passed. Shard 2 was killed at 5h30m59s against the 19800-second watchdog with
`net/kea` still compiling, having spent 1h57m on `devel/doxygen` and 1h14m on
`graphics/graphviz` first. Those arrive through kea's closure: kea LIB_DEPENDS on
`devel/log4cplus`, whose default-on `DOCS` build-depends on doxygen, whose
default-on `GRAPHVIZ` run-depends on `dot`. `freesense#61` unsets those options.

Shard 2 also held `security/strongswan` and `dns/unbound`, the next two most
expensive roots. That was not bad luck: `partition_roots.partition` balanced
shards by root count, because an unmeasured root weighed 1 while the cost table
held a single entry. Real per-root costs are now recorded in
`config/multiarch-shards.json` and `net/kea` is a measured heavy root, so the
expensive roots are spread one per shard and each shard checkpoints roughly every
three hours.

Completed batch checkpoints survive a watchdog kill, so a rerun resumes rather
than repeating the shard.

## Work required before activation

1. Merge `freesense#61` so doxygen and graphviz leave the System closure, then
   re-cut the frozen mirror against the resulting delta and refresh the pin.
2. Confirm the deployed credential broker roles match the independently invoked
   coordinator, download-writer, and channel-writer jobs.
3. Verify native requirements collection, architecture exclusions, shard balance,
   empty shards, OPTIONS mismatch repair, repository signatures and Optional reuse
   on actual FreeBSD. Exercise the job timing gate against the 5.5-hour watchdog.
4. After explicit authorization, run a second publication-disabled canary. It must
   clear both `finalize` jobs, which is what proves `cad66cc`, boot all required
   generic images, and record upstream reuse for both architectures. Only then
   prepare the Development cutover.

Neither local unit tests nor the presence of workflows establishes native build
readiness or successful publication.

## Jail seed from pkgbase

FreeBSD stopped publishing `base.txz` (2026-10-18, distribution sets removed; FreeBSD 16 ships
base as pkgbase). `pin.yml` therefore resolves the dated pkgbase repository tarball
(`snapshots/PKGBASE-REPOS/16.0-CURRENT/{amd64,aarch64}/<YYYYMMDD>/`) and records its SHA-256
from the `CHECKSUM.SHA256-<snapshot>` file next to it. The repository is unsigned, so that
checksum is the trust anchor. Upstream rotates dated directories. The resolver selects the newest date
shared by both pkgbase and both VM directories with matching revision and generation.
It rejects dates older than the pinned snapshot. The pin stores the finished jail seed.

`pin-target.yml` (job `jail_seed`) boots the pinned native worker VM and runs
`scripts/pkgbase_seed.sh` there. It installs every `FreeBSD-*` package except `set-*`, `kernel-*`,
`src*`, tests, `-dbg` and lib32 into an empty root, normalises timestamps and member order, and packs
`base.txz` (`xz -6`, single thread). The same repository gives a byte-identical seed. The seed is
content-addressed like before (`jail_seed` blob, schema v4 unchanged) and carries
`jail_seed.source` (`kind: pkgbase`, `snapshot`, `repo_url`, `repo_tar_sha256`). The worker
streams it to the host with `run-vm.sh --receive-file`. Stable pins keep their existing `base.txz` objects.

The seed job takes the host's `pkg-static` from the official pkg archive verified against
the signed catalog for that architecture. It checks the archive again in the guest and
uses the static binary directly against the empty root. This avoids implicit pkg bootstrap
in the target directory.

### Recovery after an upstream snapshot outage

A late renewal uses the 14 days of ports history immediately preceding resolution.
Its new 14-day window starts at resolution. An expired pin stays expired during the gap.
An on-time renewal still starts at the previous boundary.

When upstream has removed the dated images, an explicitly requested `pin.yml` run on
`main` can set `reuse_snapshot=true` after expiry. Leave `force_refresh`,
`security_rollover` and `archive_sources_only` off. Scheduled runs use fresh discovery.
The recovery uses the previous FreeBSD source revision, mirrored VM and jail hashes on
both architectures. It still verifies current signed catalogs, checks OSVERSION bounds,
boots workers, evaluates ports and regenerates binary seeds. A missing blob, mismatched
digest or incompatible catalog blocks renewal. Review the age and security suitability
of the previous revision before requesting recovery. The existing pin workflow writes
immutable inputs and requests automatic merging of its pin PR after CI. It does not
change a sealed Stable lock.
