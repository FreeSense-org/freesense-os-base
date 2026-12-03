# Signing the 2.0 package repository

Contract between `.github/workflows/v2-build.yml` and the build driver.

- The `repo` stage writes an unsigned repository to `<work>/out/repo`. Its stage key must not depend on signature
  files, so that the later `iso` stage keeps the signed repository instead of building it again.
- `build/sign-repo REPOSITORY KEYFILE PUBLICKEY` signs REPOSITORY in place, in a throwaway VM from the pinned image of
  `build/lock.json` on a GitHub-hosted `ubuntu-24.04` runner with `/dev/kvm`, QEMU, OVMF, xorriso and zstd. It needs only
  the `build/` folder. It verifies with PUBLICKEY: `pkg update` exits 0 even when a signature is wrong (pkg 2.9.3), so
  the check is that every package is visible with that key and none with another.
- The `sign` job is GitHub-hosted and the other heavy jobs run on the shared self-hosted runner: the private key never
  reaches that host. The job takes the unsigned repository, and the pinned builder image, from the runner as artifacts.
- The `iso` stage runs with `FREESENSE_REQUIRE_SIGNED=1` and refuses an unsigned repository.
- The public key is `keys/freesense-2.0-pkg.pub`, kept byte for byte (`.gitattributes`). The installer and the installed
  system trust that file (`signature_type: "pubkey"`); an unsigned or differently signed repository is refused.
- The private key exists only as the secret `FREESENSE_2_PKG_SIGNING_KEY_B64` of the environment `signing-2.0` in
  freesense-os-base, which accepts the branch `2.0` only. Only the `sign` job names it;
  `scripts/ci/workflow_lint.py` fails on any other use.
- The key is the 2.0 release key (created 2026-12-03; the earlier test key is retired and the publisher rejects it).
  One key signs both the System and the Optional repository. The SHA-256 of the public key file (exact bytes) is
  the protected `publish-2.0` environment variable `OPTIONAL_RELEASE_KEY_SHA256`. The publisher rejects the original
  test key and a missing or mismatched pin before acquiring credentials. Images built before the switch trust the
  old key and need a reinstall or a trusted key update.
- `optional_only=true` builds and qualifies the Optional artifact without assembling images. During qualification
  only the signed repositories and public key enter a fresh FreeBSD VM. The canary installs and removes
  Status Traffic Totals over loopback HTTP using the freshly installed System and an isolated pkg repository configuration.
- `publish_system=true` publishes the signed System repository (the stage `repo` output) to
  `v2/system/<sha256 of its tar>/amd64/` of `freesense-pkg2`, then moves `v2/channels/devel.json`, which names the
  current digest of each repository (`repositories.system`, `repositories.optional`; each with digest, URL and build ID).
  `publish_optional=true` in the same run adds the Optional digest. A run that publishes only one repository leaves the
  other entry as it is. The publisher (`scripts/ci/publish_system.py`, workflow `v2-publish-system.yml`, broker role
  `v2-system-writer`) checks the key pin, uploads payloads first and `complete.json` last, verifies each object through
  pkg2, checks the receipt of every digest it names and writes the channel file last, with `If-Match` on the ETag it read.
  A channel file of another schema or with an invalid entry is never replaced. Digest paths are never overwritten.
- `publish_optional=true` requests a separate snapshot publication. The snapshot URL uses the SHA-256 of the
  signed repository tar. The publisher verifies every object through pkg2 before reporting success. An image made
  with this option carries the verified snapshot URL. An existing image needs a new trusted key and matching
  repository configuration delivered by a trusted update or reinstall.
