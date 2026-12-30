# FreeSense release policy

This is the canonical rule set for versions, branches, tags and publication.
Workflows, CI checks, the workspace `AGENTS.md`, the `/release` skill and the
local release-guard hook all cite these rule numbers. When this file and an
older note disagree, this file wins; when this file and the code disagree,
fix one of them in the same pull request.

## Lines and version numbers

| Line | Product version (`/etc/version`) | Release ID (downloads, ISO name) | Built from |
|---|---|---|---|
| Stable | `1.1.N-RELEASE` | `1.1.N` | sealed lock `config/releases/1.1.N.json`, sources on `RELENG_1_1` |
| Stable candidate | `1.1.N-RELEASE` (the final version) | none: artifact repositories only | the same lock, `stable.yml` stage `candidate` |
| Release candidate | `1.2.0-RCn` | none: the `rc` channel only, no images yet | lock `config/release-candidates/1.2.0-RCn.json`, sources on `RELENG_1_2` (`stable.yml` stages `rc` and `rc-publish`) |
| Testing | `1.1.N-DEVELOPMENT` (N = newest lock + 1) | none: the `testing` channel only, no images | `RELENG_1_1` heads, nightly at 12:00 UTC (`testing.yml` → `stable.yml` stage `testing`) |
| Development | `1.2.0-DEVELOPMENT` | `1.2.0-dev.YYYYMMDD.G` | `main` heads, nightly at 01:00 UTC |

- `YYYYMMDD` is the UTC date of the freesense source commit (the same instant
  the build stamps as `version.buildtime`); `G` is the build generation. The
  pair is unique and sorts by build. Releases published before this scheme
  keep their old `1.2.0-gG` / `1.1.0-gG` IDs.
- Package versions are not changed by this policy: System core is
  `1.1.N_G` on Stable and `1.2.0.a.YYYYMMDD.HHMM_G` on Development, so
  `pkg version -t` keeps ordering existing installations correctly. Testing
  is `1.1.N.a.YYYYMMDD.HHMM_G`, which sorts after `1.1.(N-1)` and before the
  released `1.1.N`. A release candidate is `1.2.0.r.YYYYMMDD.HHMM_G` (System
  core) and `1.2.0.rN.*` (System ports): after every `1.2.0.a.*` Development
  build and before the released `1.2.0`.
- A Stable number is used once. It is never rebuilt with other inputs, and a
  release that is cancelled or broken is withdrawn, not reused, except for a
  verified cancellation before the candidate build starts (R2).

## Branches and tags

- `main` of `freesense`, `freesense-system-ports` and `freesense-packages` is
  Development (currently 1.2). Every feature lands there.
- `RELENG_1_1` in those three repositories is the Stable maintenance branch.
  It only takes fixes: cherry-pick from `main` with `git cherry-pick -x`
  through a pull request. A fix that exists only for 1.1 is made directly on
  the branch, and its pull request says why.
- `stable-refresh.yml` (07:30 UTC) reads the `RELENG_1_1` heads and opens the
  pull request for lock `1.1.N+1` when something changed.
- Every sealed Stable release is tagged `v1.1.N` (annotated) at the lock's
  commits in all three source repositories, and in `freesense-os-base` at the
  commit that added the lock. Tags are never moved or deleted.
- Development builds are not tagged: the release ID and the signed channel
  manifest record their exact sources.
- `RELENG_1_2` is created from `main` for the first 1.2 release candidate. From
  then on it only takes fixes for 1.2, cherry-picked from `main` like on
  `RELENG_1_1`.
- When 1.2 becomes Stable: set `stable_train` to `1.2`, `development_train` to
  `1.3` and `candidate_train` to `1.3`; `RELENG_1_1` is then frozen.

## The Testing channel

`testing` ("FreeSense 1.1 Testing") lets a test system follow Stable fixes
before they are sealed:

- It carries the newest `RELENG_1_1` build as the next patch. When `1.1.N`
  is sealed, the next nightly moves Testing to `1.1.N+1`.
- A 1.1 system can switch to Testing. While Testing is ahead of Stable the
  Stable branch is hidden (it would be a downgrade); once Stable releases
  that patch the system can switch back, and `1.1.N` installs over
  `1.1.N.a.*`.
- It is never the default channel, never moves backwards, and is never
  removed while systems may select it: installed devices refuse a manifest in
  which any channel's version drops. Development publications carry it
  forward unchanged and refuse to commit if it changed after they signed.
- It publishes no images and no release document.
- `TESTING_CHANNEL_ENABLED=true` (repository variable) turns on the nightly.

## The release candidate channel

`rc` ("FreeSense 1.2 Release Candidate") offers the coming release for a last
round of testing:

- A candidate is numbered (`1.2.0-RC1`, `-RC2`) and built from its own lock in
  `config/release-candidates/`. `candidate_train` in `config/build-policy.json`
  names the line.
- Stable 1.1 and Development 1.2 systems can choose it; it is never the default
  channel. A system that runs a candidate follows `rc` until another branch is
  chosen. Going back to Stable 1.1 needs a boot environment or a reinstall.
- It never moves backwards and is never removed while systems may select it.
  Development publications carry it forward unchanged, like Testing.
- It publishes System and Optional Packages, no images and no release document.
- The final `1.2.0` is a Stable release of its own (lock, candidate, seal). It
  installs over every candidate; candidate systems then choose Stable.
- amd64 only, unless a dispatch asks for arm64 (`testing_arm64`). The lock
  carries the arm64 inputs from the start.

## Rules

- **R1 Locked sources.** Stable is built only from a sealed lock whose three
  source commits are reachable from `RELENG_<train>`. Merged locks are
  append-only: never edit or delete `config/releases/<version>.json`.
- **R2 No reuse.** A version number is used once. A cancelled or broken
  release is recorded in `config/releases/withdrawn.json` with a reason and
  the release that supersedes it; the fix ships as the next number. A candidate
  cancelled before any component compilation or image assembly starts may be
  dispatched later with the same version under the exception below.
- **R3 Candidate, test, seal.** A Stable release is first built as a
  candidate (`stable.yml`, `stage: candidate`), upgrade-tested on a VM from
  the current Stable release, and only then sealed (`stage: seal`). The seal
  waits for a maintainer's approval in the `stable-publisher` environment and
  makes the release live on installed devices.
- **R4 Soak time.** Two Stable seals are at least `stable_soak_hours`
  (config/build-policy.json) apart. A security or broken-update fix may
  override this with `"soak_override": "<reason>"` in its lock.
- **R5 Tags.** Every sealed Stable release is tagged `v<release>` in the four
  repositories. Tags are immutable.
- **R6 Development and Testing.** Development publishes from `main` and
  Testing from `RELENG_<train>` on their nightly schedules. A manual dispatch
  of either needs an explicit request.
- **R7 Hands off publication data.** Channel manifests, R2 objects and
  download documents change only through workflows. Manual changes need an
  explicit, exact, authorized target.
- **R8 Batch Stable patches.** A Stable patch is cut for a security fix, a
  regression or broken-update fix, or a reviewed batch of changes, not per
  package. A patch always rebuilds System (its version is part of the System
  fingerprint), so an Optional-Packages-only change waits for the next patch
  unless it is a security fix.
- **R9 Release notes.** The notes of a release say which releases it
  supersedes or withdraws, and any action a user must take before updating.

- **R10 Release candidates.** A candidate is built only from its lock, whose
  source commits are reachable from `RELENG_<train>`. Locks are append-only and
  a number is used once; a broken candidate is replaced by the next number.
  `stage: rc` builds and stops. `stage: rc-publish` makes the build visible to
  devices, only after an upgrade test on a VM from the current Stable release.
  Each of the two needs its own explicit request.

## Procedures

### Release candidate (1.2.0-RCn)

1. Land the fixes on `main`, then on `RELENG_1_2` (`git cherry-pick -x`, pull
   request). For RC1, create `RELENG_1_2` from `main` in the three source
   repositories.
2. Add `config/release-candidates/1.2.0-RCn.json`: the three `RELENG_1_2` heads
   and the values of the active FreeBSD pin
   (`python3 scripts/stable_refresh.py --candidate 1.2.0-RCn --write`).
3. Dispatch `stable.yml` with `release=1.2.0-RCn`, `stage=rc`.
4. Upgrade-test the newest Stable 1.1 and Development 1.2 to the repositories
   from the run summary.
5. Dispatch `stable.yml` with the same release and `stage=rc-publish` while the
   FreeBSD pin of the lock is still active.

### Stable patch (hotfix)

1. Fix on `main` (pull request, CI green).
2. Cherry-pick to `RELENG_1_1` with `-x` (pull request, CI green).
3. Merge the `stable-refresh` lock pull request, or write the lock by hand
   from the `RELENG_1_1` heads (copy the previous lock, change `release`,
   `product_version`, the three source SHAs and `notes`).
4. Dispatch `stable.yml` with `release=1.1.N`, `stage=candidate`.
5. Upgrade-test the previous Stable release to the candidate on the release
   test VM (the run summary prints the candidate repository URLs).
6. Dispatch `stable.yml` with `release=1.1.N`, `stage=seal` and approve the
   `stable-publisher` deployment. The seal checks R1, R2 and R4, signs the
   Stable channel, tags `v1.1.N` and builds and publishes the images.

### Withdraw a release

1. Add an entry to `config/releases/withdrawn.json` (release, date, reason,
   `superseded_by`).
2. Ship the fix as the next number; its notes name the withdrawn release (R9).
3. Leftover downloads are removed only with an explicit, exact target (R7).

### Cancel a candidate before its build starts (R2 exception)

A cancelled workflow does not consume the release number when **all** of these
conditions are verified:

1. It was a `stage=candidate` run. No seal was started for the release, no
   release artifacts were published, and the version is not already withdrawn.
2. Every architecture stopped before component compilation or image assembly
   began. Queueing, planning, assigning generations, fetching inputs and starting
   a worker are preparation; they do not count as building the release. A job
   named `build` starting is not by itself proof that compilation began.
3. The merged release lock stays byte-for-byte unchanged (R1). The later run
   uses the same product sources, FreeBSD pin, mirrors, worker inputs and build
   configuration. A changed input requires the next patch number.
4. The maintainer records the cancelled run URL and the reviewed logs or worker
   evidence for every architecture, including where preparation stopped. Missing
   or inconclusive evidence does not qualify for the exception. Keep this record
   with the release's preparation evidence before dispatching again.

When these conditions hold, leave the lock in place, do not add a withdrawal,
and dispatch the same version only when explicitly requested. This exception
does not undo an existing withdrawal, permit editing a merged lock, or allow
reuse after a build has started. The normal candidate, VM test and seal sequence
still applies (R3). Changing orchestration documentation alone is not a changed
build input; changing scripts or configuration that affect the build is.

## The experimental 2.0 line

2.0 (branch `2.0`) is not a release line yet. Until it is, this is all it may
publish:

- Experimental installer ISO and cloud images, with their checksums, manifest,
  change list and completion marker, under `v2/releases/devel/<build_id>/` of
  the downloads bucket only.
- Uploaded only by the 2.0 workflow (`v2-build.yml` calling `v2-publish.yml` on
  the branch `2.0`), on an explicit manual dispatch that asks for publication,
  after its build and smoke tests passed. Never from the nightly start, and
  never by hand (R7).
- Never listed as a release: no tag, release document, website or download page
  entry, and no support. R6 applies to the dispatch.
- No channel and no package repository. Both need a release signing key and a
  change to this section first; the broker's `v2-package-writer` role is not to
  be used before then.

Nothing in `v1/`, the 1.x channels or the 1.x pipeline changes for 2.0.

## Enforcement

| Layer | Where | What it stops |
|---|---|---|
| CI | `scripts/check_release_locks.py` in `ci.yml` | edited or deleted release and candidate locks, gaps in numbering, invalid `withdrawn.json` |
| Workflow | `scripts/stable_gate.py` in `stable.yml` | building from commits outside `RELENG_<train>`, withdrawn numbers, seals inside the soak time, sealing without a finished candidate |
| GitHub | `stable-publisher` environment, tag rulesets, `RELENG_*` branch protection | unapproved seals, moved or deleted tags, unreviewed maintenance commits |
| Agents | workspace `AGENTS.md`, `/release` skill, release-guard hook | an AI dispatching, tagging, pushing or touching publication data without asking |

The pre-build cancellation exception requires the recorded human log review
above. The workflow does not infer eligibility from a `cancelled` conclusion;
its existing withdrawn-release and immutable-lock checks still apply.
