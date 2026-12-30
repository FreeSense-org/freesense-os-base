# Shared runtime for the isolated FreeBSD build jobs. Every path is derived from
# immutable inputs; complete.json is committed last.

LAST_PHASE=initialization
phase() {
  LAST_PHASE=$1
  printf 'FreeSense phase: %s\n' "${LAST_PHASE}"
}
report_phase_failure() {
  status=$?
  if [ "${status}" -ne 0 ]; then
    printf 'FreeSense phase failed: %s status=%s\n' "${LAST_PHASE}" "${status}" >&2
  fi
}
trap report_phase_failure EXIT

decode() { printf '%s' "$1" | base64 -d; }
for name in AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN R2_ENDPOINT R2_BUCKET \
  FREESENSE_REPO_SIGNING_KEY STAGE FINGERPRINT PLATFORM_ID SYSTEM_ID SOURCE_SHA \
  SYSTEM_SHA PACKAGES_SHA PACKAGES_ID OS_BASE_SHA FREEBSD_SHA PORTS_SHA JAIL_OBJECT FREEBSD_PIN_ID PACKAGE_TRAIN PRODUCT_VERSION \
  IMAGE_SHA256 WORKER_TOOLS_SHA256 GENERATION SYSTEM_GENERATION PUBLIC_BASE_URL CHANNEL CHANNEL_PAYLOAD_SHA256 \
  CHANNEL_PAYLOAD_B64 CHANNEL_SIGNATURE_B64 BUNDLE_ID CLOUD_FILESYSTEM CLOUD_VIRTUAL_SIZE_GIB \
  TARGET ARCHITECTURE PACKAGE_ARCH ABI OSVERSION ALTABI FREEBSD_TARGET FREEBSD_TARGET_ARCH POUDRIERE_ARCH KERNEL \
  EXECUTOR IMAGE_PROFILE FIRMWARE IMAGE_CAPABILITIES INSTALLER_FORMAT PUBLISH_ENABLED \
  SYSTEM_PART SYSTEM_SHARD_INDEX SYSTEM_SHARD_COUNT BINARY_SEED_OBJECT BINARY_SEED_PROVENANCE_SHA256 PREVIOUS_FREESENSE_REPOSITORY FARM_LAYOUT SHARD_POLICY_VERSION MIRROR_PLAN_OBJECT \
  FREEBSD_SRC_OBJECT PORTS_OBJECT \
  BOOT_INPUTS TARGET_MODELS PARTITION_SCHEME APPLIANCE_FILESYSTEM APPLIANCE_FORMAT APPLIANCE_COMPRESSION; do
  eval "$name=\$(decode \"\${${name}_B64}\")"
done
unset AWS_ACCESS_KEY_ID_B64 AWS_SECRET_ACCESS_KEY_B64 AWS_SESSION_TOKEN_B64
unset FREESENSE_REPO_SIGNING_KEY_B64
export HOME=/root PATH="/usr/local/sbin:/usr/local/bin:${PATH}"
export ASSUME_ALWAYS_YES=yes LC_ALL=C LANG=C TZ=UTC
umask 022
case "${STAGE}" in system|packages|iso|cloud|appliance|mirror) : ;; *) echo "invalid build stage" >&2; exit 1 ;; esac
case "${SYSTEM_SHARD_INDEX}:${SYSTEM_SHARD_COUNT}" in
  *[!0-9:]*|:*|*:) echo "invalid System shard coordinates" >&2; exit 1 ;;
esac
[ "${SYSTEM_SHARD_COUNT}" -ge 1 ] && [ "${SYSTEM_SHARD_COUNT}" -le 8 ] && \
  [ "${SYSTEM_SHARD_INDEX}" -lt "${SYSTEM_SHARD_COUNT}" ] || {
  echo "invalid System shard coordinates" >&2
  exit 1
}
case "${FARM_LAYOUT}" in legacy|delta-v1) : ;; *) echo "invalid farm layout" >&2; exit 1 ;; esac
# The legacy nineteen-shard farm is retired: only the farmless stages may
# declare it, and System and Optional are built exclusively by the delta farm.
if [ "${STAGE}" = system ] || [ "${STAGE}" = packages ]; then
  [ "${FARM_LAYOUT}" = delta-v1 ] || { echo "System and Optional require the delta farm" >&2; exit 1; }
fi
if [ "${FARM_LAYOUT}" = delta-v1 ]; then
  if [ "${SYSTEM_PART}" = full ]; then
    # The dedicated host builds a component whole, in one VM.
    [ "${SYSTEM_SHARD_INDEX}:${SYSTEM_SHARD_COUNT}" = 0:1 ] || {
      echo "a whole delta build requires default shard coordinates" >&2; exit 1;
    }
  else
    [ "${SYSTEM_SHARD_COUNT}" -eq 8 ] || { echo "delta farm requires eight shards" >&2; exit 1; }
  fi
  [ "${SHARD_POLICY_VERSION}" = dependency-cost-v2 ] || { echo "invalid shard policy version" >&2; exit 1; }
  case "${PREVIOUS_FREESENSE_REPOSITORY}" in
    '') ;;
    *[!0-9a-f]*) echo "invalid previous FreeSense repository" >&2; exit 1 ;;
    *) [ "${#PREVIOUS_FREESENSE_REPOSITORY}" -eq 64 ] || { echo "invalid previous FreeSense repository" >&2; exit 1; } ;;
  esac
  case "${STAGE}:${SYSTEM_PART}" in system:core|system:shard|system:finalize|system:full|packages:shard|packages:finalize|packages:full) : ;;
    *) echo "invalid delta farm part" >&2; exit 1 ;;
  esac
  case "${BINARY_SEED_OBJECT}" in inputs/sha256/*) : ;; *) echo "delta farm requires a pinned binary seed" >&2; exit 1 ;; esac
  [ "${#BINARY_SEED_PROVENANCE_SHA256}" -eq 64 ] || { echo "delta farm requires pinned provenance" >&2; exit 1; }
  seed_hash=${BINARY_SEED_OBJECT##*/}
  for value in "${seed_hash}" "${BINARY_SEED_PROVENANCE_SHA256}"; do
    case "${value}" in *[!0-9a-f]*) echo "invalid seed SHA-256" >&2; exit 1 ;; esac
    [ "${#value}" -eq 64 ] || { echo "invalid seed SHA-256" >&2; exit 1; }
  done
  if [ "${SYSTEM_PART}" != shard ] && [ "${SYSTEM_SHARD_INDEX}" -ne 0 ]; then
    echo "core/finalizer requires shard index zero" >&2; exit 1
  fi
elif [ "${STAGE}" = system ]; then
  case "${SYSTEM_PART}" in full|core|shard|finalize) : ;; *)
    echo "invalid System farm part" >&2; exit 1 ;;
  esac
  case "${SYSTEM_PART}" in
    full)
      [ "${SYSTEM_SHARD_INDEX}:${SYSTEM_SHARD_COUNT}" = 0:1 ] || {
        echo "a full System build requires default shard coordinates" >&2; exit 1;
      }
      ;;
    core|finalize)
      [ "${SYSTEM_SHARD_INDEX}" -eq 0 ] || {
        echo "System ${SYSTEM_PART} requires shard index zero" >&2; exit 1;
      }
      ;;
    shard)
      [ "${SYSTEM_SHARD_INDEX}" -lt "${SYSTEM_SHARD_COUNT}" ] || {
        echo "invalid general System package shard" >&2; exit 1;
      }
      ;;
  esac
else
  [ "${SYSTEM_PART}:${SYSTEM_SHARD_INDEX}:${SYSTEM_SHARD_COUNT}" = full:0:1 ] || {
    echo "System farm coordinates were supplied to a non-System stage" >&2
    exit 1
  }
fi
case "${TARGET}:${ARCHITECTURE}:${PACKAGE_ARCH}:${FREEBSD_TARGET}:${FREEBSD_TARGET_ARCH}:${POUDRIERE_ARCH}" in
  amd64:amd64:amd64:amd64:amd64:amd64.amd64) : ;;
  arm64:arm64:aarch64:arm64:aarch64:arm64.aarch64) : ;;
  *) echo "invalid target descriptor" >&2; exit 1 ;;
esac
case "${PUBLISH_ENABLED}" in true|false) : ;; *) echo "invalid publication policy" >&2; exit 1 ;; esac
case "${CHANNEL}" in devel|stable) : ;; *) echo "invalid selected channel" >&2; exit 1 ;; esac
case "${GENERATION}:${SYSTEM_GENERATION}" in
  *[!0-9:]*|:*|*:) echo "invalid build generation" >&2; exit 1 ;;
esac
if [ "${SYSTEM_GENERATION}" = 0 ]; then
  SYSTEM_GENERATION="${GENERATION}"
fi
[ "${GENERATION}" -gt 0 ] && [ "${SYSTEM_GENERATION}" -gt 0 ] || {
  echo "invalid build generation" >&2
  exit 1
}
for value in "${FINGERPRINT}" "${IMAGE_SHA256}" "${WORKER_TOOLS_SHA256}"; do
  case "${value}" in ''|*[!0-9a-f]*) echo "invalid SHA-256 build input" >&2; exit 1 ;; esac
  [ "${#value}" -eq 64 ] || { echo "invalid SHA-256 build input" >&2; exit 1; }
done
# The mirror republishes packages FreeBSD built. It has no platform image and is
# not bound to a System repository, so it carries neither identity.
if [ "${STAGE}" != mirror ]; then
  for value in "${PLATFORM_ID}" "${SYSTEM_ID}"; do
    case "${value}" in ''|*[!0-9a-f]*) echo "invalid SHA-256 build input" >&2; exit 1 ;; esac
    [ "${#value}" -eq 64 ] || { echo "invalid SHA-256 build input" >&2; exit 1; }
  done
fi
if [ "${STAGE}" = iso ] || [ "${STAGE}" = cloud ] || [ "${STAGE}" = appliance ]; then
  case "${PACKAGES_ID}" in ''|*[!0-9a-f]*) echo "invalid release Packages identity" >&2; exit 1 ;; esac
  [ "${#PACKAGES_ID}" -eq 64 ] || { echo "invalid release Packages identity" >&2; exit 1; }
  case "${BUNDLE_ID}" in ''|*[!0-9a-f]*) echo "invalid release bundle identity" >&2; exit 1 ;; esac
  [ "${#BUNDLE_ID}" -eq 64 ] || { echo "invalid release bundle identity" >&2; exit 1; }
fi
if [ "${STAGE}" = cloud ]; then
  case "${CLOUD_FILESYSTEM}" in ufs|zfs) : ;; *)
    echo "invalid cloud filesystem" >&2; exit 1 ;;
  esac
  case "${CLOUD_VIRTUAL_SIZE_GIB}" in ''|*[!0-9]*|0)
    echo "invalid cloud virtual size" >&2; exit 1 ;;
  esac
fi
case "${FREEBSD_PIN_ID}" in ''|*[!0-9a-f]*) echo "invalid FreeBSD pin identity" >&2; exit 1 ;; esac
[ "${#FREEBSD_PIN_ID}" -eq 64 ] || { echo "invalid FreeBSD pin identity" >&2; exit 1; }
printf '%s\n' "${PRODUCT_VERSION}" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+-(RELEASE|DEVELOPMENT|RC[1-9][0-9]*)$' || {
  echo "invalid product version" >&2
  exit 1
}
product_train=$(printf '%s\n' "${PRODUCT_VERSION}" | sed -E 's/^([0-9]+\.[0-9]+)\..*$/\1/')
[ "${product_train}" = "${PACKAGE_TRAIN}" ] || {
  echo "product version does not match package train" >&2
  exit 1
}
if [ "${STAGE}" = iso ] || [ "${STAGE}" = cloud ] || [ "${STAGE}" = appliance ]; then
  case "${CHANNEL_PAYLOAD_SHA256}" in ''|*[!0-9a-f]*)
    echo "release image requires the exact signed channel payload" >&2; exit 1 ;;
  esac
  [ "${#CHANNEL_PAYLOAD_SHA256}" -eq 64 ] || {
    echo "release image requires the exact signed channel payload" >&2; exit 1;
  }
  [ -n "${CHANNEL_PAYLOAD_B64}" ] || {
    echo "release image requires the exact channel payload" >&2; exit 1;
  }
  if [ "${PUBLISH_ENABLED}" = true ] && [ -z "${CHANNEL_SIGNATURE_B64}" ] && [ "${CHANNEL}" = stable ]; then
    echo "published release image requires the exact signed channel document" >&2; exit 1
  fi
fi
PREFIX=v1
RESULT="R2:${R2_BUCKET}/${PREFIX}/artifacts/${STAGE}/${FINGERPRINT}"
if [ "${STAGE}" = packages ]; then
  RESULT="R2:${R2_BUCKET}/${PREFIX}/artifacts/packages/${PACKAGE_TRAIN}/${FINGERPRINT}"
fi

install_worker_tools

phase storage-config
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
RCLONE_CONFIG=/root/.config/rclone/rclone.conf
export RCLONE_CONFIG
mkdir -p "$(dirname "${RCLONE_CONFIG}")" /root/work /root/sign
cat >"${RCLONE_CONFIG}" <<EOF
[R2]
type = s3
provider = Cloudflare
access_key_id = ${AWS_ACCESS_KEY_ID}
secret_access_key = ${AWS_SECRET_ACCESS_KEY}
session_token = ${AWS_SESSION_TOKEN}
endpoint = ${R2_ENDPOINT}
region = auto
acl = private
no_check_bucket = true
upload_cutoff = 5G
EOF
chmod 600 "${RCLONE_CONFIG}"
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
phase storage-ready

upload_immutable() {
  rclone copyto --immutable --checksum --multi-thread-streams 0 \
    --retries 10 --low-level-retries 20 "$1" "$2"
}

configure_source() {
  acquire_sources || return 1
  cd /root/freesense-src
  cp build.conf.sample build.conf

  # The source repository follows the rolling train, while a checked stable
  # build may intentionally target an older 1.0.x release. Bind packaged
  # version files to the explicit build input rather than the branch marker.
  printf '%s\n' "${PRODUCT_VERSION}" >src/etc/version

  FREESENSE_SOURCE_COMMIT_TIME=$(git show -s --format=%ct "${SOURCE_SHA}")
  case "${FREESENSE_SOURCE_COMMIT_TIME}" in
    ''|*[!0-9]*) echo "source commit timestamp is invalid" >&2; return 1 ;;
  esac
  DATESTRING=$(LC_ALL=C TZ=UTC date -r "${FREESENSE_SOURCE_COMMIT_TIME}" '+%Y%m%d-%H%M')
  BUILTDATESTRING=$(LC_ALL=C TZ=UTC date -r "${FREESENSE_SOURCE_COMMIT_TIME}" '+%a %b %d %T %Z %Y')
  SOURCE_DATE_EPOCH=${FREESENSE_SOURCE_COMMIT_TIME}
  FREESENSE_REQUIRE_SOURCE_DATE_EPOCH=1
  export FREESENSE_SOURCE_COMMIT_TIME SOURCE_DATE_EPOCH DATESTRING BUILTDATESTRING
  export FREESENSE_REQUIRE_SOURCE_DATE_EPOCH

  configure_signing || return 1
  cat >>build.conf <<EOF
export PRODUCT_NAME_SUFFIX=""
export PRODUCT_VERSION="${PRODUCT_VERSION}"
export POUDRIERE_BRANCH=main
export POUDRIERE_PORTS_GIT_URL="${ports_url}"
export POUDRIERE_PORTS_GIT_BRANCH="main"
export FREEBSD_SRC_PATCHES_DIR="${os_definition_dir}"
export FREESENSE_PORTS_COMMIT="${PORTS_SHA}"
export FREESENSE_PACKAGE_TRAIN="${PACKAGE_TRAIN}"
export PRODUCT_REVISION="${GENERATION}"
export FREESENSE_DIST_WORLD_ARCHIVE="/root/jail-base.txz"
export FREESENSE_SYSTEM_FINGERPRINT="${SYSTEM_ID}"
export FREESENSE_CHANNEL_PUBLIC_KEY_FILE="/root/sign/channel-public.pem"
export DO_NOT_SIGN_PKG_REPO=1
export FREESENSE_MAKE_JOBS_NUMBER_LIMIT=4
export TARGET="${FREEBSD_TARGET}"
export TARGET_ARCH="${FREEBSD_TARGET_ARCH}"
export ARCH_LIST="${POUDRIERE_ARCH}"
export BUILD_KERNELS="${KERNEL}"
export IGNORE_OSVERSION=yes
export ASSUME_ALWAYS_YES=yes
EOF
  phase source-ready
}

configure_poudriere() {
  config=/usr/local/etc/poudriere.conf
  mkdir -p "$(dirname "${config}")"
  temporary=${config}.tmp.$$
  rm -f "${temporary}"
  # Keep \${ABI} escaped in the file; Poudriere expands it after selecting a jail.
  cat >"${temporary}" <<'EOF'
NO_ZFS=yes
BASEFS=/usr/local/poudriere
POUDRIERE_DATA=/usr/local/poudriere/data
RESOLV_CONF=/etc/resolv.conf
DISTFILES_CACHE=/usr/ports/distfiles
CHECK_CHANGED_OPTIONS=verbose
CHECK_CHANGED_DEPS=yes
PARALLEL_JOBS=3
PREPARE_PARALLEL_JOBS=3
ALLOW_MAKE_JOBS=yes
USE_TMPFS=wrkdir
TMPFS_LIMIT=4
TMPFS_BLACKLIST="rust telegraf"
TMPFS_BLACKLIST_TMPDIR=/usr/local/poudriere/data/cache/tmp
ATOMIC_PACKAGE_REPOSITORY=yes
COMMIT_PACKAGES_ON_FAILURE=no
KEEP_OLD_PACKAGES=no
SAVE_WRKDIR=no
NOLINUX=yes
BUILD_AS_NON_ROOT=no
PKG_REPRODUCIBLE=yes
PRESERVE_TIMESTAMP=yes
BUILDER_HOSTNAME=freesense-builder
EOF
  chmod 644 "${temporary}"
  mv -f "${temporary}" "${config}"

  mkdir -p /usr/local/etc/poudriere.d /etc/pkg
  cat >/usr/local/etc/poudriere.d/pkg.conf <<'EOF'
IGNORE_OSVERSION: true
ASSUME_ALWAYS_YES: true
EOF
  # lang/go/bsd.go.mk IGNOREs the Go compilers under qemu-user, and Poudriere
  # trims IGNOREd ports and their dependents before it looks for existing
  # packages, so emulated arm64 builds skipped every Go program although the
  # mirror supplies the compilers. A .MAKEFLAGS (command-line) assignment
  # outranks the port's own: IGNORE reads empty to Poudriere, the mirrored
  # package is used, and a missing compiler is still refused by bsd.port.mk's
  # defined(IGNORE) check. This is build environment, not a package option, so
  # it lives here rather than in the audited FreeSense make.conf.
  cat >/usr/local/etc/poudriere.d/make.conf <<'EOF'
IGNORE_OSVERSION=yes
PKG_ENV+= IGNORE_OSVERSION=yes
.if defined(QEMU_EMULATING) && ${.CURDIR:M*/lang/go1[0-9][0-9]}
.MAKEFLAGS: IGNORE=
.endif
# Under qemu-user, python312 can finish staging without compiling the
# standard library bytecode. Its port passes MAKE_JOBS_NUMBER to compileall.
.if defined(QEMU_EMULATING) && ${.CURDIR:M*/lang/python312}
MAKE_JOBS_NUMBER=1
.endif
# flashrom 1.6.0's unit tests do not compile against cmocka 2.0.4. Upstream
# fixed that in flashrom 1.8.0. The tests are never installed.
# flashrom 1.8.0 looks for git at configure time and stops when it is missing,
# as in a clean Poudriere jail. FreeBSD's port turns that off since ports
# 1947cbabf6b0 (2026-12-14); mirrors cut at an earlier commit need it here.
# 1.6.0 has no such option, so it is set only when the port is not 1.6.
# Drop this block once every mirror's ports commit has 1947cbabf6b0.
.if ${.CURDIR:M*/sysutils/flashrom}
MESON_ARGS+= -Dtests=disabled
_FS_FLASHROM_16!= /usr/bin/grep -c 'flashrom-v1\.6\.' ${.CURDIR}/distinfo 2>/dev/null || true
.  if ${_FS_FLASHROM_16} == "0"
MESON_ARGS+= -Duse_git_version=disabled
.  endif
.endif
.if defined(QEMU_EMULATING) && ${.CURDIR:M*/devel/gobject-introspection}
CONFIGURE_ENV+= PYTHONFAULTHANDLER=1
.endif
EOF
  cp -f /usr/local/etc/poudriere.d/pkg.conf /usr/local/etc/pkg.conf
  cp -f /usr/local/etc/poudriere.d/pkg.conf /etc/pkg.conf
  patch_poudriere_qemu_osversion
}

# Under qemu-user emulation Poudriere puts both OSVERSION and
# ABI_FILE=/usr/lib/crt1.o into the jail's login environment, so every pkg(8)
# call in an emulated (arm64) jail prints "Both ABI_FILE and OSVERSION are set,
# ABI_FILE overrides OSVERSION" (freebsd/poudriere#1389). pkg already ignores
# OSVERSION there because ABI is unset, and bsd.port.mk reads the same value
# from the jail's /usr/include/sys/param.h when OSVERSION is absent, so dropping
# it for emulated jails only changes the log. A Poudriere without the expected
# line is left alone.
patch_poudriere_qemu_osversion() {
  common=/usr/local/share/poudriere/common.sh
  old='login_env="${login_env},ABI_FILE='
  new='login_env="${login_env%,OSVERSION=*},ABI_FILE='
  [ -f "${common}" ] || return 0
  grep -Fq "${new}" "${common}" && return 0
  if ! grep -Fq "${old}" "${common}"; then
    echo "Poudriere qemu OSVERSION patch not applicable; leaving common.sh unchanged" >&2
    return 0
  fi
  sed -i '' 's|login_env="${login_env},ABI_FILE=|login_env="${login_env%,OSVERSION=*},ABI_FILE=|' \
    "${common}"
  grep -Fq "${new}" "${common}" || {
    echo "failed to patch Poudriere qemu OSVERSION handling" >&2
    return 1
  }
}

run_poudriere_build() {
  set +e
  env IGNORE_OSVERSION=yes ASSUME_ALWAYS_YES=yes "$@"
  status=$?
  set -e
  [ "${status}" -eq 0 ] && return 0

  logs_root=${POUDRIERE_LOGS_ROOT:-/usr/local/poudriere/data/logs/bulk}
  error_list=/tmp/freesense-poudriere-error-logs.$$
  echo "FreeSense Poudriere failure diagnostics begin" >&2
  if [ -d "${logs_root}" ]; then
    find -L "${logs_root}" -type f -path '*/logs/errors/*.log' -print 2>/dev/null \
      | sort | tail -n 10 >"${error_list}"
  else
    : >"${error_list}"
  fi
  if [ -s "${error_list}" ]; then
    while IFS= read -r error_log; do
      echo "----- Poudriere error log: ${error_log} -----" >&2
      # Thousands of missing bytecode entries can bury the first failure.
      grep -Ei 'segmentation fault|fatal python error|core dumped|brokenprocesspool|signal [0-9]+' \
        "${error_log}" | head -n 10 >&2 || true
      tail -n 1200 "${error_log}" >&2 || true
      echo "----- End Poudriere error log: ${error_log} -----" >&2
    done <"${error_list}"
  else
    echo "No Poudriere logs/errors files were found; recent log files:" >&2
    find "${logs_root}" -type f -name '*.log' -print 2>/dev/null \
      | sort | tail -n 20 >&2 || true
  fi
  rm -f "${error_list}"
  echo "FreeSense Poudriere failure diagnostics end status=${status}" >&2
  return "${status}"
}

package_metadata() {
  package=$1
  metadata=$(pkg query -F "${package}" '%n|%v|%o|%q|%Q') || return 1
  [ "$(printf '%s\n' "${metadata}" | awk 'END { print NR }')" -eq 1 ] || {
    echo "package has ambiguous metadata: ${package}" >&2
    return 1
  }
  [ "$(printf '%s' "${metadata}" | awk -F '|' '{ print NF }')" -eq 5 ] || {
    echo "package has incomplete metadata: ${package}" >&2
    return 1
  }
  printf '%s\n' "${metadata}"
}

inventory_package() {
  package=$1 inventory=$2
  metadata=$(package_metadata "${package}") || return 1
  name=${metadata%%|*}
  filename=$(basename "${package}")
  sha=$(sha256 -q "${package}") || return 1
  if awk -F '|' -v name="${name}" -v filename="${filename}" \
    '$1 == name || $6 == filename { found=1 } END { exit !found }' "${inventory}"; then
    echo "sealed repository contains a duplicate package name or filename: ${name}" >&2
    return 1
  fi
  printf '%s|%s|%s|%s\n' "${metadata}" "${filename}" "${sha}" "${package}" >>"${inventory}"
}

merge_package() {
  package=$1 destination=$2 inventory=$3 duplicate_policy=$4
  metadata=$(package_metadata "${package}") || return 1
  name=${metadata%%|*}
  filename=$(basename "${package}")
  sha=$(sha256 -q "${package}") || return 1
  if [ "${duplicate_policy}" = rebuild ] && [ -f "${inventory}.rebuild" ]; then
    if awk -F '|' -v name="${name}" -v filename="${filename}" \
      '$1 == name || $2 == filename { found=1 } END { exit !found }' "${inventory}.rebuild"; then
      echo "Leaving conflicting seed package for authoritative rebuild: ${filename}"
      return 0
    fi
  fi
  existing=$(awk -F '|' -v name="${name}" -v filename="${filename}" \
    '$1 == name || $6 == filename { print; exit }' "${inventory}")
  if [ -n "${existing}" ]; then
    existing_without_path=${existing%|*}
    if { [ "${duplicate_policy}" = identical ] || [ "${duplicate_policy}" = rebuild ]; } && \
      [ "${existing_without_path}" = "${metadata}|${filename}|${sha}" ]; then
      echo "Reusing identical package already supplied by System: ${filename}"
      return 0
    fi
    if [ "${duplicate_policy}" = rebuild ]; then
      # Only disposable, unsealed delta seeds use this policy. Remember both
      # identities so a later shard cannot reintroduce a discarded variant.
      awk -F '|' -v name="${name}" -v filename="${filename}" \
        '$1 == name || $6 == filename { print $1 "|" $6 }' "${inventory}" >"${inventory}.conflicts"
      while IFS='|' read -r conflict_name conflict_file; do
        [ "${conflict_name}" != pkg ] && [ "${name}" != pkg ] || {
          echo "conflicting pkg bootstrap cannot seed Poudriere" >&2; return 1;
        }
        case "${conflict_file}" in
          ''|*/*|*..*) echo "invalid seed inventory filename" >&2; return 1 ;;
        esac
        rm -f "${destination}/${conflict_file}"
      done <"${inventory}.conflicts"
      cat "${inventory}.conflicts" >>"${inventory}.rebuild"
      printf '%s|%s\n' "${name}" "${filename}" >>"${inventory}.rebuild"
      awk -F '|' -v name="${name}" -v filename="${filename}" \
        '$1 != name && $6 != filename' "${inventory}" >"${inventory}.next"
      mv "${inventory}.next" "${inventory}"
      rm -f "${inventory}.conflicts"
      echo "Discarded conflicting delta seed for authoritative rebuild: ${name}"
      return 0
    fi
    if [ "${duplicate_policy}" = identical ] && [ "${name}" = pkg ]; then
      # The pin's official pkg and the pkg System built from the ports tree may
      # differ in version. System was composed first and its pkg is the bootstrap
      # Poudriere is seeded with, so it wins; seed_poudriere_repository still
      # requires exactly one.
      echo "Keeping the System pkg bootstrap, not the lower layer's: ${filename}"
      return 0
    fi
    echo "conflicting package name or filename while composing repository: ${name}" >&2
    return 1
  fi
  target="${destination}/${filename}"
  [ ! -e "${target}" ] || {
    echo "package destination already exists: ${target}" >&2
    return 1
  }
  temporary="${target}.part.$$"
  rm -f "${temporary}"
  cp "${package}" "${temporary}" || { rm -f "${temporary}"; return 1; }
  [ "$(sha256 -q "${temporary}")" = "${sha}" ] || {
    rm -f "${temporary}"
    echo "package copy checksum mismatch: ${filename}" >&2
    return 1
  }
  mv "${temporary}" "${target}"
  printf '%s|%s|%s|%s\n' "${metadata}" "${filename}" "${sha}" "${target}" >>"${inventory}"
}

publish_system_checkpoint() {
  checkpoint_kind=$1 checkpoint_id=$2 checkpoint_directory=$3
  checkpoint_batch=${CHECKPOINT_BATCH:-0}
  checkpoint_farm="${RESULT}/checkpoints/${ARCHITECTURE}/${FREEBSD_PIN_ID}/${PREVIOUS_FREESENSE_REPOSITORY:-none}/${SHARD_POLICY_VERSION}/farm-${SYSTEM_SHARD_COUNT}"
  case "${checkpoint_kind}" in
    core) checkpoint_result="${checkpoint_farm}/core/batch-${checkpoint_batch}" ;;
    shard) checkpoint_result="${checkpoint_farm}/shards/${checkpoint_id}/batch-${checkpoint_batch}" ;;
    *) echo "invalid System checkpoint kind" >&2; return 1 ;;
  esac
  checkpoint_items=/tmp/freesense-checkpoint-items.$$
  checkpoint_inventory=/tmp/freesense-checkpoint-inventory.$$
  checkpoint_marker=${checkpoint_directory}/complete.json
  checkpoint_count=0

  case "${checkpoint_kind}:${checkpoint_id}" in
    core:core|shard:[0-7]) : ;;
    *) echo "invalid System checkpoint identity" >&2; return 1 ;;
  esac
  [ -d "${checkpoint_directory}/All" ] || {
    echo "System checkpoint has no package directory" >&2
    return 1
  }
  : >"${checkpoint_items}"
  : >"${checkpoint_inventory}"
  for package in "${checkpoint_directory}"/All/*.pkg; do
    [ -f "${package}" ] && [ ! -L "${package}" ] || continue
    metadata=$(package_metadata "${package}") || return 1
    name=${metadata%%|*}
    remainder=${metadata#*|}; version=${remainder%%|*}
    remainder=${remainder#*|}; origin=${remainder%%|*}
    remainder=${remainder#*|}; flavor=${remainder%%|*}
    subpackage=${remainder#*|}
    filename=$(basename "${package}")
    sha=$(sha256 -q "${package}")
    size=$(stat -f %z "${package}")
    inventory_package "${package}" "${checkpoint_inventory}" || return 1
    jq -cn --arg file "${filename}" --arg sha256 "${sha}" --argjson size "${size}" \
      --arg name "${name}" --arg version "${version}" --arg origin "${origin}" \
      --arg flavor "${flavor}" --arg subpackage "${subpackage}" \
      '{file:$file,sha256:$sha256,size:$size,name:$name,version:$version,origin:$origin,flavor:$flavor,subpackage:$subpackage}' \
      >>"${checkpoint_items}"
    checkpoint_count=$((checkpoint_count + 1))
  done
  [ "${checkpoint_count}" -gt 0 ] || {
    echo "System checkpoint contains no packages" >&2
    return 1
  }
  jq -s --arg kind "${checkpoint_kind}" --arg id "${checkpoint_id}" \
    --arg fingerprint "${FINGERPRINT}" --arg platform "${PLATFORM_ID}" \
    --arg system "${SYSTEM_ID}" --arg source "${SOURCE_SHA}" \
    --arg system_ports "${SYSTEM_SHA}" --arg os_definition "${OS_BASE_SHA}" \
    --arg freebsd "${FREEBSD_SHA}" --arg ports "${PORTS_SHA}" \
    --arg freebsd_pin_id "${FREEBSD_PIN_ID}" --arg package_train "${PACKAGE_TRAIN}" \
    --arg architecture "${ARCHITECTURE}" --arg package_arch "${PACKAGE_ARCH}" \
    --arg signing_public_key "${derived_fingerprint}" \
    --argjson generation "${GENERATION}" --argjson shard_count "${SYSTEM_SHARD_COUNT}" \
    '{schema_version:"freesense.system-checkpoint/v1",kind:$kind,id:$id,
      fingerprint:$fingerprint,generation:$generation,architecture:$architecture,
      package_arch:$package_arch,shard_count:$shard_count,
      inputs:{platform:$platform,system:$system,source:$source,system_ports:$system_ports,
        os_definition:$os_definition,freebsd:$freebsd,ports:$ports,
        freebsd_pin_id:$freebsd_pin_id,package_train:$package_train,
        signing_public_key:$signing_public_key},packages:.}' \
    "${checkpoint_items}" >"${checkpoint_marker}"
  if [ "${FARM_LAYOUT}" = delta-v1 ]; then
    checkpoint_roots=/tmp/checkpoint-roots.json
    roots_file=/root/freesense-src/tools/conf/pfPorts/poudriere_bulk
    [ ! -f /tmp/checkpoint-current-roots ] || roots_file=/tmp/checkpoint-current-roots
    if [ -f "${roots_file}" ]; then
      jq -Rsc 'split("\n") | map(select(length > 0))' "${roots_file}" >"${checkpoint_roots}"
    else
      printf '[]\n' >"${checkpoint_roots}"
    fi
    jq --arg stage "${STAGE}" --arg packages "${PACKAGES_SHA}" --arg executor "${EXECUTOR}" \
      --arg seed "${BINARY_SEED_OBJECT}" --arg policy "${SHARD_POLICY_VERSION}" --argjson batch "${checkpoint_batch}" \
      --arg pin "${FREEBSD_PIN_ID}" --arg previous "${PREVIOUS_FREESENSE_REPOSITORY}" --slurpfile roots "${checkpoint_roots}" '
      .schema_version = "freesense.cumulative-batch-checkpoint/v1" | .stage = $stage | .batch = $batch |
      .policy = $policy | .pin = $pin | .roots = $roots[0] |
      .inputs.packages = $packages | .inputs.executor = $executor | .inputs.binary_seed = $seed |
      .inputs.previous_freesense_repository = $previous
    ' "${checkpoint_marker}" >"${checkpoint_marker}.next"
    mv "${checkpoint_marker}.next" "${checkpoint_marker}"
    if [ "${checkpoint_batch}" -gt 0 ]; then
      previous_batch=$((checkpoint_batch - 1))
      case "${checkpoint_kind}" in
        core) previous_result="${checkpoint_farm}/core/batch-${previous_batch}" ;;
        shard) previous_result="${checkpoint_farm}/shards/${checkpoint_id}/batch-${previous_batch}" ;;
      esac
      rclone cat "${previous_result}/complete.json" >"${checkpoint_marker}.previous" || {
        echo "cumulative checkpoint has no preceding batch" >&2; return 1;
      }
      jq -e --slurpfile old "${checkpoint_marker}.previous" '. as $new |
        ($old[0].batch + 1 == $new.batch) and
        (all($old[0].roots[]; . as $root | any($new.roots[]; . == $root))) and
        (all($old[0].packages[]; . as $package |
          any($new.packages[]; .name == $package.name and .sha256 == $package.sha256)))
      ' "${checkpoint_marker}" >/dev/null || {
        echo "cumulative checkpoint changed completed roots or package bytes" >&2; return 1;
      }
      rm -f "${checkpoint_marker}.previous"
    fi
  fi
  phase system-checkpoint-publish
  for package in "${checkpoint_directory}"/All/*.pkg; do
    [ -f "${package}" ] || continue
    upload_immutable "${package}" \
      "${checkpoint_result}/${PACKAGE_ARCH}/All/$(basename "${package}")"
  done
  upload_immutable "${checkpoint_marker}" "${checkpoint_result}/complete.json"
  rm -f "${checkpoint_items}" "${checkpoint_inventory}"
  phase system-checkpoint-complete
}

latest_checkpoint_batch() {
  latest_kind=$1 latest_id=$2
  latest_farm="${RESULT}/checkpoints/${ARCHITECTURE}/${FREEBSD_PIN_ID}/${PREVIOUS_FREESENSE_REPOSITORY:-none}/${SHARD_POLICY_VERSION}/farm-${SYSTEM_SHARD_COUNT}"
  case "${latest_kind}" in core) latest_source="${latest_farm}/core" ;; shard) latest_source="${latest_farm}/shards/${latest_id}" ;; *) return 1 ;; esac
  rclone lsf --dirs-only "${latest_source}" 2>/dev/null | sed -nE 's#^batch-([0-9]+)/$#\1#p' | sort -n | tail -1
}

fetch_system_checkpoint() {
  checkpoint_kind=$1 checkpoint_id=$2 checkpoint_destination=$3
  checkpoint_batch=${CHECKPOINT_BATCH:-0}
  checkpoint_farm="${RESULT}/checkpoints/${ARCHITECTURE}/${FREEBSD_PIN_ID}/${PREVIOUS_FREESENSE_REPOSITORY:-none}/${SHARD_POLICY_VERSION}/farm-${SYSTEM_SHARD_COUNT}"
  case "${checkpoint_kind}" in
    core) checkpoint_source="${checkpoint_farm}/core/batch-${checkpoint_batch}" ;;
    shard) checkpoint_source="${checkpoint_farm}/shards/${checkpoint_id}/batch-${checkpoint_batch}" ;;
    *) echo "invalid System checkpoint kind" >&2; return 1 ;;
  esac
  checkpoint_part=${checkpoint_destination}.part.$$
  checkpoint_expected=/tmp/freesense-checkpoint-expected.$$
  checkpoint_actual=/tmp/freesense-checkpoint-actual.$$
  checkpoint_seen=/tmp/freesense-checkpoint-seen.$$

  rm -rf "${checkpoint_part}" "${checkpoint_destination}"
  mkdir -p "${checkpoint_part}"
  phase system-checkpoint-fetch
  rclone copy --error-on-no-transfer --retries 10 --low-level-retries 20 \
    "${checkpoint_source}" "${checkpoint_part}"
  marker=${checkpoint_part}/complete.json
  checkpoint_schema=freesense.system-checkpoint/v1
  if [ "${FARM_LAYOUT}" = delta-v1 ]; then
    checkpoint_schema=freesense.cumulative-batch-checkpoint/v1
    jq -e --arg stage "${STAGE}" --arg packages "${PACKAGES_SHA}" --arg executor "${EXECUTOR}" \
      --arg seed "${BINARY_SEED_OBJECT}" --arg policy "${SHARD_POLICY_VERSION}" --arg pin "${FREEBSD_PIN_ID}" --argjson batch "${checkpoint_batch}" \
      --arg previous "${PREVIOUS_FREESENSE_REPOSITORY}" '
      .stage == $stage and .batch == $batch and .inputs.packages == $packages and
      .policy == $policy and .pin == $pin and (.roots | type == "array") and
      .inputs.executor == $executor and .inputs.binary_seed == $seed and
      .inputs.previous_freesense_repository == $previous
    ' "${marker}" >/dev/null || { echo "checkpoint executor/seed/component mismatch" >&2; return 1; }
  fi
  jq -e --arg kind "${checkpoint_kind}" --arg id "${checkpoint_id}" \
    --arg checkpoint_schema "${checkpoint_schema}" \
    --arg fingerprint "${FINGERPRINT}" --arg platform "${PLATFORM_ID}" \
    --arg system "${SYSTEM_ID}" --arg source "${SOURCE_SHA}" \
    --arg system_ports "${SYSTEM_SHA}" --arg os_definition "${OS_BASE_SHA}" \
    --arg freebsd "${FREEBSD_SHA}" --arg ports "${PORTS_SHA}" \
    --arg freebsd_pin_id "${FREEBSD_PIN_ID}" --arg package_train "${PACKAGE_TRAIN}" \
    --arg architecture "${ARCHITECTURE}" --arg package_arch "${PACKAGE_ARCH}" \
    --arg signing_public_key "${derived_fingerprint}" \
    --argjson generation "${GENERATION}" --argjson shard_count "${SYSTEM_SHARD_COUNT}" '
      .schema_version == $checkpoint_schema and .kind == $kind and .id == $id and
      .fingerprint == $fingerprint and .generation == $generation and
      .architecture == $architecture and .package_arch == $package_arch and
      .shard_count == $shard_count and .inputs.platform == $platform and
      .inputs.system == $system and .inputs.source == $source and
      .inputs.system_ports == $system_ports and .inputs.os_definition == $os_definition and
      .inputs.freebsd == $freebsd and .inputs.ports == $ports and
      .inputs.freebsd_pin_id == $freebsd_pin_id and .inputs.package_train == $package_train and
      .inputs.signing_public_key == $signing_public_key and
      (.packages | type == "array" and length > 0) and
      all(.packages[];
        (.file | type == "string" and test("^[A-Za-z0-9][A-Za-z0-9+,.@_~-]*[.]pkg$")) and
        (.sha256 | type == "string" and test("^[0-9a-f]{64}$")) and
        (.size | type == "number" and . > 0 and floor == .) and
        (.name | type == "string" and length > 0) and
        (.version | type == "string" and length > 0) and
        (.origin | type == "string") and
        (.flavor | type == "string") and (.subpackage | type == "string"))
    ' "${marker}" >/dev/null || {
    echo "invalid System checkpoint marker: ${checkpoint_kind}/${checkpoint_id}" >&2
    cat "${marker}" >&2
    return 1
  }
  jq -r '.packages[] | [.file,.sha256,(.size|tostring),.name,.version,.origin,.flavor,.subpackage] | @tsv' \
    "${marker}" | LC_ALL=C sort >"${checkpoint_expected}"
  cut -f 1 "${checkpoint_expected}" | uniq -d >"${checkpoint_seen}"
  [ ! -s "${checkpoint_seen}" ] || {
    echo "System checkpoint contains duplicate filenames" >&2
    return 1
  }
  find "${checkpoint_part}/${PACKAGE_ARCH}/All" -type f -name '*.pkg' -exec basename {} \; \
    | LC_ALL=C sort >"${checkpoint_actual}"
  cut -f 1 "${checkpoint_expected}" | cmp -s - "${checkpoint_actual}" || {
    echo "System checkpoint payload differs from its marker" >&2
    return 1
  }
  tab=$(printf '\t')
  while IFS="${tab}" read -r filename sha size name version origin flavor subpackage; do
    package=${checkpoint_part}/${PACKAGE_ARCH}/All/${filename}
    [ "$(stat -f %z "${package}")" = "${size}" ] && \
      [ "$(sha256 -q "${package}")" = "${sha}" ] || {
      echo "System checkpoint package integrity mismatch: ${filename}" >&2
      return 1
    }
    [ "$(package_metadata "${package}")" = "${name}|${version}|${origin}|${flavor}|${subpackage}" ] || {
      echo "System checkpoint package metadata mismatch: ${filename}" >&2
      return 1
    }
  done <"${checkpoint_expected}"
  rm -f "${checkpoint_expected}" "${checkpoint_actual}" "${checkpoint_seen}"
  mv "${checkpoint_part}" "${checkpoint_destination}"
  phase system-checkpoint-ready
}

seed_poudriere_repository() {
  source_repository=$1
  jail_name="FreeSense_main_${FREEBSD_TARGET_ARCH}"
  repository="/usr/local/poudriere/data/packages/${jail_name}-FreeSense_main"
  jail_version_file="/usr/local/etc/poudriere.d/jails/${jail_name}/version"
  staging=${repository}.part.$$
  seed_inventory=/tmp/system-seed-inventory.$$
  package_count=0
  pkg_count=0
  pkg_filename=
  pkg_found=

  [ -d "${source_repository}/All" ] || {
    echo "System repository has no package directory" >&2
    return 1
  }
  [ -s "${jail_version_file}" ] || {
    echo "Poudriere jail has no version marker" >&2
    return 1
  }
  [ "$(awk 'END { print NR }' "${jail_version_file}")" -eq 1 ] || {
    echo "Poudriere jail version marker is not one line" >&2
    return 1
  }

  rm -rf "${repository}" "${staging}"
  mkdir -p "${staging}/All" "${staging}/Latest"
  : >"${seed_inventory}"
  for package in "${source_repository}"/All/*.pkg; do
    [ -f "${package}" ] || continue
    metadata=$(package_metadata "${package}") || return 1
    name=${metadata%%|*}
    merge_package "${package}" "${staging}/All" "${seed_inventory}" reject || return 1
    package_count=$((package_count + 1))
    if [ "${name}" = pkg ]; then
      pkg_count=$((pkg_count + 1))
      pkg_filename=$(basename "${package}")
      pkg_found="${pkg_found} ${pkg_filename}"
    fi
  done
  [ "${package_count}" -gt 0 ] || {
    echo "System repository is empty" >&2
    return 1
  }
  [ "${pkg_count}" -eq 1 ] || {
    echo "pkg diagnostic: directory entries: $(ls -la "${source_repository}/All" | grep -i ' pkg' | tr '
' ';')" >&2
    echo "pkg diagnostic: seed inventory: $(grep -i '^pkg|' "${seed_inventory}" | cut -c1-200 | tr '
' ';')" >&2
    echo "pkg diagnostic: composed inventory: $(grep -i '^pkg|' /tmp/optional-farm-seed-inventory 2>/dev/null | cut -c1-200 | tr '
' ';')" >&2
    echo "pkg diagnostic: files named pkg-2*: $(find /root -name 'pkg-2*.pkg' 2>/dev/null | tr '
' ' ')" >&2
    echo "pkg diagnostic: inventory lines for pkg-2*: $(grep -h 'pkg-2' /tmp/*inventory* 2>/dev/null | cut -c1-240 | tr '
' ';')" >&2
    echo "pkg diagnostic: source ${source_repository}, inventories: $(ls /tmp/*inventory* 2>/dev/null | tr '
' ' ')" >&2
    for diagnostic in "${source_repository}"/All/pkg-*.pkg; do
      [ -f "${diagnostic}" ] || continue
      echo "pkg candidate: ${diagnostic##*/} -> $(pkg query -F "${diagnostic}" '%n|%v|%o|%q|%Q' 2>&1)" >&2
    done
    echo "System repository must contain exactly one pkg bootstrap package (found ${pkg_count} of ${package_count} packages:${pkg_found:- none})" >&2
    return 1
  }

  ln -s "../All/${pkg_filename}" "${staging}/Latest/pkg.pkg"
  [ "$(realpath "${staging}/Latest/pkg.pkg")" = "${staging}/All/${pkg_filename}" ] || {
    echo "Poudriere pkg bootstrap link is invalid" >&2
    return 1
  }
  cp "${jail_version_file}" "${staging}/.jailversion"
  pkg repo "${staging}"
  [ -s "${staging}/meta.conf" ] || {
    echo "Poudriere seed catalog was not generated" >&2
    return 1
  }

  mv "${staging}" "${repository}"
  [ -f "${repository}/Latest/pkg.pkg" ] || return 1
  rm -f "${seed_inventory}"

  # A mirror is deliberately larger than the bulk list: it supplies the whole
  # lower layer, and the roots we build reach only part of it. pkgclean would
  # delete the rest and the next batch would rebuild it from source --
  # succeeding, slowly, without a word -- so that seed opts out.
  #
  # The pin-time binary seed is the opposite case and must NOT opt out. It is
  # accepted only where it lies inside the bulk list's closure, and pkgclean is
  # what prunes the Poudriere repository back to that closure before
  # compose_system_repository merges it into the signed artifact. Skip it there
  # and the seed's whole contents -- including the upstream closure of the
  # Optional roots, which share one seed bundle -- get published inside the
  # System repository.
  if [ -n "${MIRROR_PLAN_OBJECT}" ]; then
    FREESENSE_KEEP_SEEDED_PACKAGES=1
    export FREESENSE_KEEP_SEEDED_PACKAGES
  fi
}

poudriere_latest_repository() {
  repository="/usr/local/poudriere/data/packages/FreeSense_main_${FREEBSD_TARGET_ARCH}-FreeSense_main"
  latest=${repository}/.latest
  [ -L "${latest}" ] || { echo "Poudriere repository has no atomic .latest link" >&2; return 1; }
  resolved=$(realpath "${latest}") || return 1
  case "${resolved}" in
    "${repository}"/.real_*) : ;;
    *) echo "Poudriere .latest escapes its expected repository" >&2; return 1 ;;
  esac
  [ -d "${resolved}/All" ] || { echo "Poudriere repository has no package directory" >&2; return 1; }
  printf '%s\n' "${resolved}"
}

create_jail() {
  phase poudriere-jail
  [ -s /root/jail-base.txz ] || fetch_input "${JAIL_OBJECT}" /root/jail-base.txz
  poudriere_cross_args=
  if [ "${FREEBSD_TARGET_ARCH}" = aarch64 ] && [ "${EXECUTOR}" = amd64-cross-qemu-user ]; then
    command -v qemu-aarch64-static >/dev/null || {
      echo "the pinned worker-tools bundle is missing qemu-aarch64-static" >&2
      return 1
    }
    service qemu_user_static forcestart >/dev/null
    binmiscctl lookup aarch64 >/dev/null || { echo "aarch64 binmisc registration is missing" >&2; return 1; }
    poudriere_cross_args="-X"
  fi
  poudriere jail -c -j "FreeSense_main_${FREEBSD_TARGET_ARCH}" -a "${POUDRIERE_ARCH}" \
    -v 16.0-CURRENT -m tar=/root/jail-base.txz ${poudriere_cross_args}
  jail_root="/usr/local/poudriere/jails/FreeSense_main_${FREEBSD_TARGET_ARCH}"
  if [ -d "${jail_root}" ]; then
    mkdir -p "${jail_root}/usr/local/etc" "${jail_root}/etc"
    cp -f /usr/local/etc/poudriere.d/pkg.conf "${jail_root}/usr/local/etc/pkg.conf"
    cp -f /usr/local/etc/poudriere.d/pkg.conf "${jail_root}/etc/pkg.conf"
    if [ "${FREEBSD_TARGET_ARCH}" = aarch64 ]; then
      mkdir -p "${jail_root}/usr/local/bin" "${jail_root}/bin"
      cp -f /usr/local/bin/qemu-aarch64-static "${jail_root}/usr/local/bin/"
      cp -f /usr/local/bin/qemu-aarch64-static "${jail_root}/bin/"
    fi
    cat >>"${jail_root}/etc/make.conf" <<'EOF'
IGNORE_OSVERSION=yes
PKG_ENV+= IGNORE_OSVERSION=yes
EOF
  fi
  if [ "${FREEBSD_TARGET_ARCH}" = aarch64 ]; then
    probe="${jail_root}/bin/echo"
    file "${probe}" | grep -q 'ARM aarch64' || { echo "aarch64 jail probe has wrong architecture" >&2; return 1; }
    if [ "${EXECUTOR}" = native-arm64 ]; then
      [ "$(uname -p)" = aarch64 ] || { echo "native ARM64 executor has wrong host" >&2; return 1; }
      chroot "${jail_root}" /bin/echo freesense-aarch64-probe
    else
      qemu-aarch64-static -L "${jail_root}" "${probe}" freesense-aarch64-probe
    fi \
      | grep -qx freesense-aarch64-probe || {
      echo "aarch64 target executable probe failed" >&2; return 1;
    }
  fi
  phase poudriere-jail-ready
}

verify_repository() (
  set -eu
  set -o pipefail
  repository=$1
  archive=${repository}/packagesite.pkg
  work=$(mktemp -d /tmp/freesense-repository.XXXXXX)
  trap 'rm -rf "${work}"' EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM

  [ -s "${archive}" ] || {
    echo "repository has no signed package catalog" >&2
    return 1
  }
  [ -s /root/sign/repo.pub ] || {
    echo "trusted repository public key is missing" >&2
    return 1
  }
  tar -xpf "${archive}" -C "${work}" packagesite.yaml packagesite.yaml.sig
  for file in packagesite.yaml packagesite.yaml.sig; do
    [ -f "${work}/${file}" ] && [ ! -L "${work}/${file}" ] || {
      echo "signed repository catalog member is invalid: ${file}" >&2
      return 1
    }
  done
  digest=$(sha256 -q "${work}/packagesite.yaml")
  printf '%s' "${digest}" | openssl dgst -sha256 -verify /root/sign/repo.pub \
    -signature "${work}/packagesite.yaml.sig" >/dev/null

  strict_arch=${PACKAGE_ARCH:+yes}
  jq -Rr \
    --arg expected_abi "${ABI:-FreeBSD:16:amd64}" \
    --arg expected_altabi "${ALTABI:-freebsd:16:x86:64}" \
    --arg expected_arch "FreeBSD:16:${PACKAGE_ARCH:-amd64}" \
    --arg strict_arch "${strict_arch}" '
    select(length > 0) | fromjson |
    if ((.arch == $expected_abi or .arch == $expected_altabi or .arch == $expected_arch or
         .arch == "freebsd:16:*" or .arch == "FreeBSD:16:*" or .arch == "*:*" or
         ($strict_arch == "" and (.arch == null))) and
        (.repopath | type) == "string" and
        (.repopath | test("^All/[^/]+[.]pkg$")) and
        ((.repopath | test("[\\t\\r\\n]")) | not) and
        (.sum | type) == "string" and
        (.sum as $sum |
         (($sum | test("^[0-9a-f]{64}$")) or
          (((($sum | startswith("0$")) or ($sum | startswith("5$"))) and
            ($sum[2:] | test("^[ybndrfg8ejkmcpqxot1uwisza345h769]{52}$")))) or
          (($sum | startswith("1$")) and ($sum[2:] | test("^[0-9a-f]{64}$"))) or
          (($sum | startswith("2$")) and
           ($sum[2:] | test("^[ybndrfg8ejkmcpqxot1uwisza345h769]{103}$"))))))
    then [.repopath, .sum] | @tsv
    else error("invalid signed package catalog record")
    end
  ' "${work}/packagesite.yaml" | LC_ALL=C sort >"${work}/expected"
  [ -s "${work}/expected" ] || {
    echo "signed package catalog is empty" >&2
    return 1
  }

  cut -f 1 "${work}/expected" >"${work}/expected-paths"
  : >"${work}/actual-paths"
  for package in "${repository}"/All/*.pkg; do
    if [ ! -e "${package}" ] && [ ! -L "${package}" ]; then
      continue
    fi
    [ -f "${package}" ] && [ ! -L "${package}" ] || {
      echo "repository package member is not a regular file: ${package##*/}" >&2
      return 1
    }
    printf 'All/%s\n' "${package##*/}" >>"${work}/actual-paths"
  done
  LC_ALL=C sort -o "${work}/actual-paths" "${work}/actual-paths"
  cmp -s "${work}/expected-paths" "${work}/actual-paths" || {
    echo "repository packages do not match the signed catalog" >&2
    return 1
  }

  tab=$(printf '\t')
  while IFS="${tab}" read -r repopath checksum; do
    package=${repository}/${repopath}
    pkg checksum -q -c "${checksum}" "${package}" || {
      echo "repository package checksum does not match the signed catalog: ${repopath}" >&2
      return 1
    }
  done <"${work}/expected"
)

create_source_archive() {
  phase source-archive
  source_time=${FREESENSE_SOURCE_COMMIT_TIME:-}
  case "${source_time}" in
    ''|*[!0-9]*) echo "source commit timestamp is invalid" >&2; return 1 ;;
  esac
  mkdir -p /usr/ports/distfiles
  rm -f /usr/ports/distfiles/freesense-src.tar.gz
  TZ=UTC gtar --sort=name --format=pax --mtime="@${source_time}" \
    --owner=0 --group=0 --numeric-owner \
    --pax-option=delete=atime,delete=ctime \
    --use-compress-program='/usr/bin/gzip -n' \
    -cf /usr/ports/distfiles/freesense-src.tar.gz -C /root \
    --exclude='freesense-src/.git' --exclude='freesense-src/tmp' \
    --exclude='freesense-src/logs' freesense-src
  phase source-archive-ready
}

# The layered repository's core invariant, made mechanical.
#
# FreeSense publishes only the sealed delta, and every name in it is distinct
# from the mirror's. If a package escapes the delta -- because Poudriere decided
# a seeded mirror package was stale and rebuilt it, or because a ports overlay
# change landed without a pin refresh -- it would ship unsuffixed and pkg would
# be free to substitute it for the upstream build, or the other way round. That
# failure is silent at install time, so it has to be loud here.
#
# All three arguments are newline-separated package-name lists; the caller
# produces them with pkg query, which keeps this function's logic testable.
# Install the repository signing key and bind it to the product's trust anchor.
#
# Split out of configure_source so a stage that signs a repository without
# building one -- the frozen upstream mirror -- gets the same three-way check:
# the key the runner verified against config/channel-signing-public.pem, the
# public half derived here, and the fingerprint compiled into the product's
# trusted keys directory must all agree.
configure_signing() {
  phase repository-signing-key
  if [ -n "${FREESENSE_REPO_SIGNING_KEY}" ]; then
    printf '%s' "${FREESENSE_REPO_SIGNING_KEY}" >/root/sign/repo.key
    chmod 400 /root/sign/repo.key
    openssl pkey -in /root/sign/repo.key -pubout -out /root/sign/repo.pub >/dev/null 2>&1
  elif { [ "${STAGE}" = system ] || [ "${STAGE}" = packages ]; } && \
      { [ "${SYSTEM_PART}" = core ] || [ "${SYSTEM_PART}" = shard ]; }; then
    cp /root/os-definition/config/channel-signing-public.pem /root/sign/repo.pub
  else
    echo "repository signing key is missing" >&2
    return 1
  fi
  chmod 444 /root/sign/repo.pub
  cp /root/sign/repo.pub /root/sign/channel-public.pem
  chmod 444 /root/sign/channel-public.pem
  trusted_fingerprint=$(sed -n \
    's/^[[:space:]]*fingerprint:[[:space:]]*"\([0-9a-fA-F]\{64\}\)"[[:space:]]*$/\1/p' \
    /root/freesense-src/src/usr/local/share/FreeSense/keys/pkg/trusted/freesense | \
    tr '[:upper:]' '[:lower:]')
  derived_fingerprint=$(sha256 -q /root/sign/repo.pub)
  if [ "${trusted_fingerprint}" != "${derived_fingerprint}" ]; then
    echo "trusted package fingerprint does not match the repository signing key" >&2
    return 1
  fi
  phase repository-signing-key-ready
}

# Publish the frozen upstream mirror.
#
# Deliberately not publish_repository: that records package provenance by
# re-deriving port directory hashes from the overlays, which says nothing about
# a package FreeBSD built. The mirror's provenance is its chain back to the
# signed catalogue instead, and complete.json records that rather than a build.
publish_mirror() {
  directory=$1
  phase mirror-publish
  test -s "${directory}/mirror-provenance.json"
  test -n "$(find "${directory}/All" -type f -name '*.pkg' -print -quit)"
  find "${directory}" -type f ! -name complete.json | while IFS= read -r file; do
    relative=${file#"${directory}/"}
    upload_immutable "${file}" "${RESULT}/${PACKAGE_ARCH}/${relative}"
  done
  jq -n --arg stage "${STAGE}" --arg fingerprint "${FINGERPRINT}" \
    --arg architecture "${ARCHITECTURE}" --arg package_arch "${PACKAGE_ARCH}" \
    --arg abi "${ABI}" --arg freebsd_pin_id "${FREEBSD_PIN_ID}" \
    --arg mirror_plan "${MIRROR_PLAN_OBJECT}" \
    --arg mirror_provenance "$(sha256 -q "${directory}/mirror-provenance.json")" \
    --arg catalog_sha256 "$(jq -er .catalog_sha256 "${directory}/mirror-provenance.json")" \
    --arg ports_commit "$(jq -er .ports_commit "${directory}/mirror-provenance.json")" \
    --arg os_definition "${OS_BASE_SHA}" --arg worker_image "${IMAGE_SHA256}" \
    --arg worker_tools "${WORKER_TOOLS_SHA256}" \
    --arg signing_public_key "${derived_fingerprint}" \
    --argjson generation "${GENERATION}" \
    '{schema_version:"freesense.artifact/v1",stage:$stage,fingerprint:$fingerprint,
      generation:$generation,architecture:$architecture,package_arch:$package_arch,
      inputs:{abi:$abi,freebsd_pin_id:$freebsd_pin_id,mirror_plan:$mirror_plan,
              mirror_provenance_sha256:$mirror_provenance,catalog_sha256:$catalog_sha256,
              ports_commit:$ports_commit,os_definition:$os_definition,
              worker_image:$worker_image,worker_tools:$worker_tools,
              signing_public_key:$signing_public_key}}' \
    >"${directory}/complete.json"
  upload_immutable "${directory}/complete.json" "${RESULT}/complete.json"
  phase mirror-complete
}

verify_delta_layer() {
  published=$1 sealed=$2 mirrored=$3
  phase delta-layer-verify
  work=$(mktemp -d) || return 1
  for list in published sealed mirrored; do
    eval "source_list=\${${list}}"
    LC_ALL=C sort -u "${source_list}" >"${work}/${list}" || { rm -rf "${work}"; return 1; }
  done
  [ -s "${work}/published" ] || {
    echo "FreeSense layer published no packages" >&2
    rm -rf "${work}"
    return 1
  }
  escaped=$(LC_ALL=C comm -23 "${work}/published" "${work}/sealed")
  shadowed=$(LC_ALL=C comm -12 "${work}/published" "${work}/mirrored")
  rm -rf "${work}"
  [ -z "${escaped}" ] || {
    echo "published packages are outside the sealed delta: $(echo ${escaped})" >&2
    return 1
  }
  [ -z "${shadowed}" ] || {
    echo "published packages shadow the mirror by name: $(echo ${shadowed})" >&2
    return 1
  }
  phase delta-layer-verified
}

sign_repository() {
  directory=$1
  phase repository-sign
  test -s /root/sign/repo.key
  cat >/root/sign/sign.sh <<'EOF'
#!/bin/sh
set -e
read -t 2 sum
[ -n "${sum}" ]
echo SIGNATURE
printf '%s' "${sum}" | /usr/bin/openssl dgst -sign /root/sign/repo.key -sha256 -binary
echo
echo CERT
cat /root/sign/repo.pub
echo END
EOF
  chmod 700 /root/sign/sign.sh
  pkg repo "${directory}" signing_command: /root/sign/sign.sh
  phase repository-signed
}

publish_repository() {
  directory=$1
  record_upstream_provenance "${directory}"
  record_package_provenance "${directory}"
  phase repository-publish
  test -n "$(find "${directory}/All" -type f -name '*.pkg' -print -quit)"
  # Packages reused from the previous build are byte-identical to files that
  # repository already holds in R2. Copy those server-side instead of uploading
  # them again from the VM, and upload the rest in one parallel transfer
  # rather than one rclone process per file. Both stay --immutable.
  publish_upload=/tmp/publish-upload.txt
  publish_same=/tmp/publish-same.txt
  : >"${publish_upload}"
  : >"${publish_same}"
  previous_repository=/root/previous-freesense-repository
  (cd "${directory}" && find . -type f ! -name complete.json | sed 's,^\./,,' | sort) | while IFS= read -r relative; do
    if [ -n "${PREVIOUS_FREESENSE_REPOSITORY}" ] && [ -f "${previous_repository}/${relative}" ] && \
      cmp -s "${directory}/${relative}" "${previous_repository}/${relative}"; then
      printf '%s\n' "${relative}" >>"${publish_same}"
    else
      printf '%s\n' "${relative}" >>"${publish_upload}"
    fi
  done
  # These S3 prefixes always denote directories. A trailing slash prevents
  # rclone from probing the bare architecture key as a standalone object.
  if [ -s "${publish_same}" ]; then
    previous_kind=system
    [ "${STAGE}" != packages ] || previous_kind="packages/${PACKAGE_TRAIN}"
    if ! rclone copy --immutable --checksum --files-from-raw "${publish_same}" \
      --transfers 16 --retries 10 --low-level-retries 20 \
      "R2:${R2_BUCKET}/${PREFIX}/artifacts/${previous_kind}/${PREVIOUS_FREESENSE_REPOSITORY}/${PACKAGE_ARCH}/" \
      "${RESULT}/${PACKAGE_ARCH}/"; then
      echo "Server-side copy from the previous repository failed; uploading those files instead." >&2
      cat "${publish_same}" >>"${publish_upload}"
      : >"${publish_same}"
    fi
  fi
  if [ -s "${publish_upload}" ]; then
    rclone copy --immutable --checksum --files-from-raw "${publish_upload}" \
      --transfers 8 --multi-thread-streams 0 --retries 10 --low-level-retries 20 \
      "${directory}" "${RESULT}/${PACKAGE_ARCH}/"
  fi
  echo "Repository published: $(wc -l <"${publish_upload}" | tr -d ' ') uploaded," \
    "$(wc -l <"${publish_same}" | tr -d ' ') copied server-side from ${PREVIOUS_FREESENSE_REPOSITORY:-none}"
  jq -n --arg stage "${STAGE}" --arg fingerprint "${FINGERPRINT}" \
    --arg platform "${PLATFORM_ID}" --arg system "${SYSTEM_ID}" \
    --arg source "${SOURCE_SHA}" --arg system_ports "${SYSTEM_SHA}" \
    --arg packages "${PACKAGES_SHA}" --arg freebsd "${FREEBSD_SHA}" \
    --arg ports "${PORTS_SHA}" --arg package_train "${PACKAGE_TRAIN}" \
    --arg os_definition "${OS_BASE_SHA}" --arg worker_image "${IMAGE_SHA256}" \
    --arg worker_tools "${WORKER_TOOLS_SHA256}" \
    --arg freebsd_pin_id "${FREEBSD_PIN_ID}" \
    --arg package_provenance "$(sha256 -q "${directory}/package-provenance.json")" \
    --arg jail_object "${JAIL_OBJECT}" --arg signing_public_key "${derived_fingerprint}" \
    --arg architecture "${ARCHITECTURE}" --arg package_arch "${PACKAGE_ARCH}" \
    --arg image_profile "${IMAGE_PROFILE}" --arg firmware "${FIRMWARE}" \
    --argjson capabilities "${IMAGE_CAPABILITIES}" --argjson generation "${GENERATION}" \
    '{schema_version:"freesense.artifact/v1",stage:$stage,fingerprint:$fingerprint,generation:$generation,architecture:$architecture,package_arch:$package_arch,platform:$image_profile,firmware:($firmware|split(",")),capabilities:$capabilities,inputs:{platform:$platform,system:$system,source:$source,system_ports:$system_ports,freebsd:$freebsd,ports:$ports,freebsd_pin_id:$freebsd_pin_id,package_train:$package_train,package_provenance_sha256:$package_provenance,os_definition:$os_definition,worker_image:$worker_image,worker_tools:$worker_tools,jail_object:$jail_object,signing_public_key:$signing_public_key}} | if $stage == "packages" then .inputs.packages = $packages | .inputs.built_against_system = $system else . end' \
    >"${directory}/complete.json"
  if [ -n "${BINARY_SEED_OBJECT}" ]; then
    jq --arg seed "${BINARY_SEED_OBJECT}" --arg executor "${EXECUTOR}" \
      --arg provenance "$(sha256 -q "${directory}/upstream-provenance.json")" '
      .inputs.binary_seed = $seed | .inputs.executor = $executor |
      .inputs.upstream_provenance_sha256 = $provenance
    ' "${directory}/complete.json" >"${directory}/complete.json.next"
    mv "${directory}/complete.json.next" "${directory}/complete.json"
  fi
  upload_immutable "${directory}/complete.json" "${RESULT}/complete.json"
  phase repository-complete
}

record_package_provenance() {
  provenance_repository=$1
  # Optional: also write the provenance digested the old way (see
  # package_provenance.py LEGACY_IGNORED_LINE) for the previous-repository seed.
  provenance_legacy_output=${2:-}
  provenance_inventory=/tmp/package-provenance-inventory.jsonl
  : >"${provenance_inventory}"
  for provenance_package in "${provenance_repository}"/All/*.pkg; do
    [ -f "${provenance_package}" ] || continue
    provenance_name=$(pkg query -F "${provenance_package}" '%n')
    provenance_version=$(pkg query -F "${provenance_package}" '%v')
    provenance_origin=$(pkg query -F "${provenance_package}" '%o')
    pkg query -F "${provenance_package}" '%Ok|%Ov' | jq -Rn '[inputs | split("|") | {(.[0]): (.[1] == "on")}] | add // {}' >/tmp/provenance-options.json
    pkg query -F "${provenance_package}" '%dn|%do|%dv' | jq -Rn '[inputs | split("|") | {(.[0]): {origin:.[1],version:.[2]}}] | add // {}' >/tmp/provenance-dependencies.json
    jq -cn --arg name "${provenance_name}" --arg version "${provenance_version}" \
      --arg origin "${provenance_origin}" --slurpfile options /tmp/provenance-options.json \
      --slurpfile dependencies /tmp/provenance-dependencies.json \
      '{name:$name,version:$version,origin:$origin,options:$options[0],dependencies:$dependencies[0]}' \
      >>"${provenance_inventory}"
  done
  jq -s . "${provenance_inventory}" >/tmp/package-provenance-inventory.json
  provenance_policy=/root/os-definition/config/multiarch-shards.json
  provenance_overlays="--overlay /root/freesense-system-ports"
  if [ "${STAGE}" = packages ]; then
    provenance_policy=/root/freesense-packages/architecture-policy.json
    provenance_overlays="--overlay /root/freesense-packages --overlay /root/freesense-system-ports"
  fi
  # The core packages are cut from the staged chroot and the built kernel by
  # core_pkg_create, not from a port, so no ports tree or overlay holds their
  # origin. Their provenance is the revisions they were cut from; binding those
  # here keeps a dependent's effective digest moving when the kernel moves.
  core_inputs_sha256=$(printf '%s\n' "${SOURCE_SHA}" "${FREEBSD_SHA}" "${SYSTEM_SHA}" \
    "${OS_BASE_SHA}" "${KERNEL}" "${PACKAGE_ARCH}" | sha256 -q)
  python_bin=$(command -v python3 || command -v python3.11)
  provenance_legacy_args=""
  [ -z "${provenance_legacy_output}" ] || provenance_legacy_args="--legacy-output ${provenance_legacy_output}"
  # shellcheck disable=SC2086
  "${python_bin}" /root/os-definition/scripts/package_provenance.py \
    --inventory /tmp/package-provenance-inventory.json \
    --ports /usr/local/poudriere/ports/FreeSense_main ${provenance_overlays} \
    --make-config /usr/local/etc/poudriere.d/FreeSense_main-make.conf \
    --architecture-policy "${provenance_policy}" --abi "${ABI}" --osversion "${OSVERSION}" \
    --product FreeSense --core-inputs-sha256 "${core_inputs_sha256}" \
    --output "${provenance_repository}/package-provenance.json" ${provenance_legacy_args}
}

load_previous_freesense_seed() {
  [ -n "${PREVIOUS_FREESENSE_REPOSITORY}" ] || return 0
  previous_kind=system
  [ "${STAGE}" != packages ] || previous_kind="packages/${PACKAGE_TRAIN}"
  fetch_repository "${previous_kind}" "${PREVIOUS_FREESENSE_REPOSITORY}" /root/previous-freesense-repository
  jq -e --arg pin "${FREEBSD_PIN_ID}" '.inputs.freebsd_pin_id == $pin and (.inputs.package_provenance_sha256 | test("^[0-9a-f]{64}$"))' \
    /root/previous-freesense-repository/complete.json >/dev/null || { echo "previous repository pin/provenance mismatch" >&2; return 1; }
  [ "$(sha256 -q /root/previous-freesense-repository/package-provenance.json)" = \
    "$(jq -r .inputs.package_provenance_sha256 /root/previous-freesense-repository/complete.json)" ] || {
    echo "previous repository provenance checksum mismatch" >&2; return 1;
  }
  cp /root/previous-freesense-repository/package-provenance.json /tmp/previous-package-provenance.json
  # What the current trees say about the packages the previous repository
  # holds: the same names, versions, options and dependencies, digested against
  # today's port directories, overlays and build configuration. A package
  # whose digest still equals the recorded one was built from exactly what
  # would be built now. (This used to describe an empty directory, so nothing
  # was ever accepted and every build compiled all of its own ports.)
  rm -rf /tmp/current-package-provenance-repository
  mkdir -p /tmp/current-package-provenance-repository/All
  for previous_package in /root/previous-freesense-repository/All/*.pkg; do
    [ -f "${previous_package}" ] || continue
    ln -s "${previous_package}" /tmp/current-package-provenance-repository/All/
  done
  record_package_provenance /tmp/current-package-provenance-repository /tmp/current-package-provenance-legacy.json
  python_bin=$(command -v python3 || command -v python3.11)
  "${python_bin}" - /tmp/previous-package-provenance.json \
    /tmp/current-package-provenance-repository/package-provenance.json /tmp/previous-selection.json \
    /tmp/current-package-provenance-legacy.json <<'PY'
import json, sys
sys.path.insert(0, "/root/os-definition/scripts")
from package_provenance import select
old, current, output, legacy = map(__import__('pathlib').Path, sys.argv[1:])
output.write_text(json.dumps(select(json.loads(old.read_text()), json.loads(current.read_text()),
                                    pin_unchanged=True, legacy=json.loads(legacy.read_text())),
                             sort_keys=True, separators=(",", ":")) + "\n")
PY
  # Say why packages are not reused; without it a seed that rejects every
  # package looks the same in the log as one that was never offered.
  jq -r '"FreeSense seed: \(.accepted | length) accepted, \(.rejected | length) rejected by provenance",
    (.rejected | to_entries | .[:15][] | "  not reused: \(.key) (\(.value))")' /tmp/previous-selection.json
  rm -rf /root/previous-freesense-seed
  mkdir -p /root/previous-freesense-seed/All
  jq -r '.accepted[]' /tmp/previous-selection.json | while IFS= read -r accepted_name; do
    accepted_count=0
    for accepted_package in /root/previous-freesense-repository/All/*.pkg; do
      [ "$(pkg query -F "${accepted_package}" '%n')" = "${accepted_name}" ] || continue
      cp "${accepted_package}" /root/previous-freesense-seed/All/
      accepted_count=$((accepted_count + 1))
    done
    [ "${accepted_count}" -eq 1 ] || { echo "ambiguous previous package: ${accepted_name}" >&2; return 1; }
  done
}

# Fetch the frozen mirror this build layers on, bound to the plan it was cut
# from.
#
# One input rather than two. The plan's fingerprint IS the mirror's artifact id,
# and the mirror's own marker records the plan it was built from, so the two
# identities check each other instead of being trusted separately. Given
# MIRROR_ID and MIRROR_PLAN_OBJECT as independent inputs, a stale copy-paste
# between two workflow blocks would seed one snapshot's bytes while building
# another's root list -- and nothing would fail, because each artifact is
# internally consistent. The result would be a signed repository built against
# the wrong lower layer.
#
# The ports commit is checked too. Poudriere decides a seeded package is current
# by comparing it against the ports tree; if the tree is not at the commit the
# mirror was computed from, that comparison fails and Poudriere rebuilds from
# source -- quietly turning a delta build back into a full one.
#
# delta_packages is required although nothing here reads it yet. It is the name
# list the post-build escape check needs, and demanding it now means this path
# cannot be switched on before that check can exist -- which is how
# verify_delta_layer came to be written, tested and called from nowhere.
fetch_delta_mirror() {
  case "${MIRROR_PLAN_OBJECT}" in
    inputs/sha256/*) : ;;
    *) echo "a delta build requires a pinned mirror plan object" >&2; return 1 ;;
  esac
  phase delta-mirror-plan
  fetch_input "${MIRROR_PLAN_OBJECT}" /root/mirror-plan.json
  jq -e --arg abi "${ABI}" --arg architecture "${ARCHITECTURE}" --arg ports "${PORTS_SHA}" '
    .schema_version == "freesense.mirror-plan/v1" and .abi == $abi and
    .architecture == $architecture and
    (.packages | type == "array" and length > 0) and
    (.fingerprint | test("^[0-9a-f]{64}$")) and
    (.component_roots | type) == "object" and
    (.component_roots.system | type) == "array" and
    (.component_roots.optional | type) == "array" and
    (.delta_packages | type == "array" and length > 0) and
    .ports_commit == $ports
  ' /root/mirror-plan.json >/dev/null || {
    echo "the mirror plan does not describe this target" >&2
    echo "  plan ports commit: $(jq -r '.ports_commit // "?"' /root/mirror-plan.json)" >&2
    echo "  this build's tree:  ${PORTS_SHA}" >&2
    return 1
  }
  MIRROR_ID=$(jq -r .fingerprint /root/mirror-plan.json)
  export MIRROR_ID
  phase delta-mirror-fetch
  fetch_repository mirror "${MIRROR_ID}" /root/mirror-repo
  # fetch_repository proved the artifact is the one the plan names. Prove the
  # converse: this mirror must have been built from this plan.
  jq -e --arg object "${MIRROR_PLAN_OBJECT}" '.inputs.mirror_plan == $object' \
    /root/mirror-repo/complete.json >/dev/null || {
    echo "the fetched mirror was not built from this plan" >&2
    return 1
  }
  phase delta-mirror-ready
}

# A port an overlay changes is built from source, so the mirror plan must not
# list it as a prebuilt mirror package. A plan cut before the overlay existed
# still does: the stage then compiles its own copy anyway, and composing the
# repositories fails hours later on two different packages of one name
# (softflowd, runs 37123254611 and 37131607890). Refuse before building.
verify_mirror_plan_current() {
  phase mirror-plan-overlay-check
  stale_work=$(mktemp -d) || return 1
  for stale_overlay in "$@"; do
    [ -d "${stale_overlay}" ] || continue
    (cd "${stale_overlay}" && find . -mindepth 3 -maxdepth 3 -type f -name Makefile) \
      | sed -e 's,^\./,,' -e 's,/Makefile$,,'
  done | LC_ALL=C sort -u >"${stale_work}/overlaid"
  jq -r '.packages[].origin' "${MIRROR_PLAN_FILE:-/root/mirror-plan.json}" | tr -d '\r' | sed 's/@.*//' \
    | LC_ALL=C sort -u >"${stale_work}/mirrored"
  stale_origins=$(LC_ALL=C comm -12 "${stale_work}/overlaid" "${stale_work}/mirrored")
  rm -rf "${stale_work}"
  [ -z "${stale_origins}" ] || {
    echo "the pinned mirror plan predates these overlaid ports and still lists them as prebuilt:" >&2
    printf '  %s\n' ${stale_origins} >&2
    echo "re-cut the mirror plan first: run pin-mirrors.yml with recut=true" >&2
    return 1
  }
}

# Everything a delta build produced must be something the plan meant us to
# build, or something the mirror supplied. A third category means Poudriere
# pulled a port into the queue that nothing sanctioned -- a stale seed, a
# dependency that did not match, a root that resolved differently -- and built
# it from source. That is how a delta build turns back into a full one, and it
# does it without failing: the repository signs, verifies and publishes, only
# slower and larger than it should be.
#
# The roots cannot bound this, because Poudriere resolves dependencies itself.
# Only the delta's package names can.
verify_delta_build() {
  delta_repository=$1 delta_plan=$2
  phase delta-build-verify
  delta_work=$(mktemp -d) || return 1
  # comm compares byte for byte, so a plan serialised with CRLF would put
  # every name in a file of its own and make every package look escaped.
  jq -r '.packages[].name' "${delta_plan}" | tr -d '\r' \
    | LC_ALL=C sort -u >"${delta_work}/mirrored"
  jq -r '.delta_packages[]' "${delta_plan}" | tr -d '\r' \
    | LC_ALL=C sort -u >"${delta_work}/sealed"
  LC_ALL=C sort -u "${delta_work}/mirrored" "${delta_work}/sealed" \
    >"${delta_work}/allowed"
  [ -s "${delta_work}/allowed" ] || {
    echo "the sealed plan allows no packages at all" >&2
    rm -rf "${delta_work}"
    return 1
  }
  : >"${delta_work}/built"
  for delta_package in "${delta_repository}"/All/*.pkg; do
    [ -f "${delta_package}" ] || continue
    delta_metadata=$(package_metadata "${delta_package}") || {
      rm -rf "${delta_work}"
      return 1
    }
    printf '%s\n' "${delta_metadata%%|*}" >>"${delta_work}/built"
  done
  LC_ALL=C sort -u -o "${delta_work}/built" "${delta_work}/built"
  [ -s "${delta_work}/built" ] || {
    echo "the delta build produced no packages" >&2
    rm -rf "${delta_work}"
    return 1
  }
  delta_escaped=$(LC_ALL=C comm -23 "${delta_work}/built" "${delta_work}/allowed")
  rm -rf "${delta_work}"
  [ -z "${delta_escaped}" ] || {
    echo "the build produced packages the sealed plan does not sanction:" >&2
    printf '  %s\n' ${delta_escaped} >&2
    return 1
  }
  phase delta-build-verified
}

# The roots one stage must build, from the sealed plan. The other stage's roots
# and the reverse-dependency cascade are deliberately absent: Poudriere resolves
# a cascade port when a root reaches it, so listing it here would only make each
# stage build the other stage's cascade.
write_delta_bulk() {
  delta_component=$1
  case "${delta_component}" in
    system|optional) : ;;
    *) echo "unknown delta component: ${delta_component}" >&2; return 1 ;;
  esac
  jq -r --arg component "${delta_component}" '.component_roots[$component][]' \
    /root/mirror-plan.json >/tmp/delta-roots
  [ -s /tmp/delta-roots ] || {
    echo "the sealed plan gives ${delta_component} no roots to build" >&2
    return 1
  }
  grep -Eqv '^[A-Za-z0-9][A-Za-z0-9+_.@-]*/[A-Za-z0-9][A-Za-z0-9+_.@-]*$' /tmp/delta-roots && {
    echo "the sealed plan contains an unusable port origin" >&2
    return 1
  }
  cp /tmp/delta-roots tools/conf/pfPorts/poudriere_bulk
  printf 'FreeSense %s delta roots (%s):\n' \
    "${delta_component}" "$(awk 'END { print NR }' /tmp/delta-roots)"
  cat /tmp/delta-roots
}

# Runs in a subshell for the reason given above merge_previous_seed: merge_package
# assigns inventory as a global, and packages.sh keeps its Optional inventory in
# a variable of that name. Run in the caller's shell, this left it pointing at
# the merged seed's inventory, so every lower-layer package, pkg included, looked
# already supplied and was never copied, and System's own pkg conflicted.
prepare_merged_binary_seed() (
  load_binary_seed
  load_previous_freesense_seed
  rm -rf /root/merged-binary-seed
  mkdir -p /root/merged-binary-seed/All
  merged_inventory=/tmp/merged-binary-seed-inventory
  : >"${merged_inventory}"
  rm -f "${merged_inventory}.rebuild"
  for seed_package in /root/binary-seed/All/*.pkg /root/previous-freesense-seed/All/*.pkg; do
    [ -f "${seed_package}" ] || continue
    merge_package "${seed_package}" /root/merged-binary-seed/All "${merged_inventory}" rebuild
  done
)

# A previous repository that cannot be used (a different pin, or no recorded
# provenance) must never fail the build: it is only a shortcut. Say so and
# build without it.
load_previous_freesense_seed_if_usable() (
  load_previous_freesense_seed || {
    echo "previous FreeSense repository unusable as a seed; building without it" >&2
    rm -rf /root/previous-freesense-seed
  }
)

# Both seed functions run in a subshell. merge_package assigns package,
# destination, inventory and duplicate_policy as globals, and the stage
# scripts keep their own inventory in one of them: running these in the caller's
# shell once repointed it, so the Optional seed silently lost the mirror's
# packages (including pkg) and Poudriere refused to start.
# Add the previous FreeSense repository's unchanged packages (see
# load_previous_freesense_seed) to a seed under construction. Poudriere then
# rebuilds only what actually changed, and what depends on it, instead of
# compiling every source-built port again whenever a stage's fingerprint moves.
# Whatever the seed already holds, or the optional repository named by the
# third argument supplies, wins, and a previous package the sealed plan no
# longer sanctions is left out, so none of them can turn into a verification
# error.
#   $1  repository directory being composed (packages go in $1/All)
#   $2  its package inventory, as merge_package keeps it
#   $3  further repository whose package names take precedence (optional)
merge_previous_seed() (
  seed_destination=$1 seed_inventory_file=$2 authoritative=${3:-}
  jq -r '(.packages[].name), (.delta_packages[])' /root/mirror-plan.json | tr -d '\r' \
    | LC_ALL=C sort -u >/tmp/previous-seed-sanctioned
  : >/tmp/previous-seed-authoritative
  if [ -n "${authoritative}" ]; then
    for authoritative_package in "${authoritative}"/All/*.pkg; do
      [ -f "${authoritative_package}" ] || continue
      pkg query -F "${authoritative_package}" '%n'
    done | LC_ALL=C sort -u >/tmp/previous-seed-authoritative
  fi
  reused=0
  for previous_package in /root/previous-freesense-seed/All/*.pkg; do
    [ -f "${previous_package}" ] || continue
    previous_name=$(pkg query -F "${previous_package}" '%n')
    grep -Fqx -- "${previous_name}" /tmp/previous-seed-sanctioned || {
      echo "Previous package no longer in the sealed plan, not reused: ${previous_name}"
      continue
    }
    grep -Fqx -- "${previous_name}" /tmp/previous-seed-authoritative && {
      echo "Package supplied elsewhere, previous copy not reused: ${previous_name}"
      continue
    }
    if awk -F '|' -v name="${previous_name}" '$1 == name { found=1 } END { exit !found }' \
        "${seed_inventory_file}"; then
      echo "Seed already supplies ${previous_name}; previous copy not reused"
      continue
    fi
    merge_package "${previous_package}" "${seed_destination}/All" "${seed_inventory_file}" identical
    reused=$((reused + 1))
  done
  echo "FreeSense seed: ${reused} unchanged package(s) reused from the previous repository ${PREVIOUS_FREESENSE_REPOSITORY:-none}"
)

# The frozen mirror plus the previous FreeSense repository's unchanged packages.
#   $1  repository to compose into (default /root/mirror-previous-seed)
#   $2  further repository whose package names take precedence (optional)
prepare_mirror_seed() (
  mirror_seed=${1:-/root/mirror-previous-seed}
  load_previous_freesense_seed_if_usable
  rm -rf "${mirror_seed}"
  mkdir -p "${mirror_seed}/All"
  mirror_seed_inventory=/tmp/mirror-previous-seed-inventory
  : >"${mirror_seed_inventory}"
  for mirror_package in /root/mirror-repo/All/*.pkg; do
    [ -f "${mirror_package}" ] || continue
    merge_package "${mirror_package}" "${mirror_seed}/All" "${mirror_seed_inventory}" identical
  done
  merge_previous_seed "${mirror_seed}" "${mirror_seed_inventory}" "${2:-}"
)

# The seed is a pin-time product. Runtime has no upstream repository URL and
# Poudriere remains responsible for rebuilding incompatible or missing bytes.
load_binary_seed() {
  [ -n "${BINARY_SEED_OBJECT}" ] || return 0
  [ -f /root/binary-seed/provenance.json ] && return 0
  fetch_input "${BINARY_SEED_OBJECT}" /root/binary-seed.tar
  mkdir -p /root/binary-seed
  tar -tf /root/binary-seed.tar | while IFS= read -r member; do
    case "${member}" in
      provenance.json) : ;;
      All/*.pkg)
        case "${member#All/}" in ''|*/*|*[!A-Za-z0-9+,.@_~-]*) echo "unsafe seed member" >&2; exit 1 ;; esac ;;
      *) echo "unexpected seed archive member" >&2; exit 1 ;;
    esac
  done
  tar -xpf /root/binary-seed.tar -C /root/binary-seed
  [ "$(sha256 -q /root/binary-seed/provenance.json)" = "${BINARY_SEED_PROVENANCE_SHA256}" ] || {
    echo "binary seed provenance hash mismatch" >&2; return 1;
  }
  # An amd64 seed need not carry lang/rust: amd64 builds it from source when the
  # official package does not match the pinned ports tree (pin 2026-10-24).
  jq -e --arg abi "${ABI}" '
    .schema_version == "freesense.binary-seed/v1" and .abi == $abi and
    (.packages | type == "array" and length > 0) and
    (($abi | endswith(":amd64")) or any(.packages[]; .name == "rust" and .origin == "lang/rust")) and
    all(.packages[]; .abi == $abi and
      (.file | test("^All/[A-Za-z0-9][A-Za-z0-9+,.@_~-]*[.]pkg$")) and
      (.sha256 | test("^[0-9a-f]{64}$")))
  ' /root/binary-seed/provenance.json >/dev/null
  jq -r '.packages[] | [.file,.sha256,(.size|tostring),.name,.version,.origin] | @tsv' \
    /root/binary-seed/provenance.json >/tmp/binary-seed-checks
  tab=$(printf '\t')
  while IFS="${tab}" read -r filename sha size name version origin; do
    package=/root/binary-seed/${filename}
    [ -f "${package}" ] && [ ! -L "${package}" ] && \
      [ "$(sha256 -q "${package}")" = "${sha}" ] && \
      [ "$(stat -f %z "${package}")" = "${size}" ] && \
      [ "$(pkg query -F "${package}" '%n|%v|%o|%q')" = "${name}|${version}|${origin}|${ABI}" ] || {
      echo "binary seed package integrity or ABI mismatch" >&2; return 1;
    }
  done </tmp/binary-seed-checks
}

record_upstream_provenance() {
  # Which packages in the published repository came from upstream rather than
  # from us, and what proves it. With a mirror that proof is the mirror's own
  # record of the signed catalogue it was cut from; the pin-time binary seed is
  # not consulted, and must not be -- load_binary_seed validates the seed's own
  # shape, and it fails silently because its jq output goes to /dev/null.
  if [ -n "${MIRROR_PLAN_OBJECT}" ]; then
    upstream_provenance=/root/mirror-repo/mirror-provenance.json
    [ -s "${upstream_provenance}" ] || {
      echo "the fetched mirror carries no provenance" >&2
      return 1
    }
    : >/tmp/upstream-reused.jsonl
    for package in "$1"/All/*.pkg; do
      [ -f "${package}" ] || continue
      sha=$(sha256 -q "${package}")
      jq -c --arg sha "${sha}" '.packages[] | select(.sha256 == $sha)' \
        "${upstream_provenance}" >>/tmp/upstream-reused.jsonl
    done
    jq -s --arg seed "${MIRROR_PLAN_OBJECT}" --arg abi "${ABI}" \
      '{schema_version:"freesense.upstream-provenance/v1",binary_seed:$seed,abi:$abi,packages:.}' \
      /tmp/upstream-reused.jsonl >"$1/upstream-provenance.json"
    return 0
  fi
  [ -n "${BINARY_SEED_OBJECT}" ] || return 0
  load_binary_seed
  : >/tmp/upstream-reused.jsonl
  for package in "$1"/All/*.pkg; do
    [ -f "${package}" ] || continue
    sha=$(sha256 -q "${package}")
    jq -c --arg sha "${sha}" '.packages[] | select(.sha256 == $sha)' \
      /root/binary-seed/provenance.json >>/tmp/upstream-reused.jsonl
  done
  jq -s --arg seed "${BINARY_SEED_OBJECT}" --arg abi "${ABI}" \
    '{schema_version:"freesense.upstream-provenance/v1",binary_seed:$seed,abi:$abi,packages:.}' \
    /tmp/upstream-reused.jsonl >"$1/upstream-provenance.json"
}
