const GITHUB_ISSUER = "https://token.actions.githubusercontent.com";
const GITHUB_JWKS_URL =
  "https://token.actions.githubusercontent.com/.well-known/jwks";
const GITHUB_REPOSITORY = "FreeSense-org/freesense-os-base";
const GITHUB_REPOSITORY_ID = "1307808114";
const GITHUB_REPOSITORY_OWNER_ID = "297040764";
const GITHUB_SUBJECT_PREFIX =
  "repo:FreeSense-org@297040764/freesense-os-base@1307808114";
const GITHUB_AUDIENCE = "https://r2-credentials.freesense.org";
const MAIN_REF = "refs/heads/main";
const R2_PREFIX = "v1";
const REGION = "auto";
// The experimental 2.0 line publishes from its own branch, into its own object
// prefix. Everything else stays bound to MAIN_REF and R2_PREFIX.
const V2_REF = "refs/heads/2.0";
const V2_PREFIX = "v2";

const SYSTEM_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/system.yml@${MAIN_REF}`;
const PACKAGES_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/packages.yml@${MAIN_REF}`;
const RUNNER_BUILD_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/runner-build.yml@${MAIN_REF}`;
const STABLE_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/stable.yml@${MAIN_REF}`;
const ARM64_EXPERIMENTAL_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/arm64-experimental.yml@${MAIN_REF}`;
const MULTIARCH_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/development-multiarch.yml@${MAIN_REF}`;
const COMPONENT_FARM_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/component-farm.yml@${MAIN_REF}`;
const MULTIARCH_PUBLISH_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/development-multiarch-publish.yml@${MAIN_REF}`;
const QUALIFIED_PUBLISH_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/publish-qualified-development.yml@${MAIN_REF}`;
const BUILD_ENTRY_WORKFLOWS = Object.freeze([
  SYSTEM_WORKFLOW,
  PACKAGES_WORKFLOW,
  STABLE_WORKFLOW,
  ARM64_EXPERIMENTAL_WORKFLOW,
  MULTIARCH_WORKFLOW,
  `${GITHUB_REPOSITORY}/.github/workflows/release.yml@${MAIN_REF}`,
]);
const PIN_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/pin.yml@${MAIN_REF}`;
const PIN_TARGET_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/pin-target.yml@${MAIN_REF}`;
const RELEASE_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/release.yml@${MAIN_REF}`;
const BROKER_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/broker.yml@${MAIN_REF}`;
const RETENTION_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/retention.yml@${MAIN_REF}`;
const MIRROR_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/mirror.yml@${MAIN_REF}`;
const V2_BUILD_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/v2-build.yml@${V2_REF}`;
const V2_PUBLISH_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/v2-publish.yml@${V2_REF}`;
const V2_PUBLISH_OPTIONAL_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/v2-publish-optional.yml@${V2_REF}`;
const V2_PUBLISH_SYSTEM_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/v2-publish-system.yml@${V2_REF}`;
const V2_PROMOTE_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/v2-promote.yml@${V2_REF}`;
const V2_PIN_WORKFLOW =
  `${GITHUB_REPOSITORY}/.github/workflows/v2-pin.yml@${V2_REF}`;
// The 2.0 pipeline moved to its own repository. Its v2-* roles (`builder: true`)
// are also issued to workflows of this repository, bound to its main branch;
// every other role, and the same roles for freesense-os-base, are unchanged.
const BUILDER_REPOSITORY = "FreeSense-org/freesense-builder";
const BUILDER_REPOSITORY_ID = "1485009300";
const BUILDER_SUBJECT_PREFIX =
  "repo:FreeSense-org@297040764/freesense-builder@1485009300";
const BUILDER_REF = "refs/heads/main";

function v2Workflows(repository, ref) {
  const file = (name) => `${repository}/.github/workflows/${name}@${ref}`;
  return Object.freeze({
    build: file("v2-build.yml"),
    publish: file("v2-publish.yml"),
    publishOptional: file("v2-publish-optional.yml"),
    publishSystem: file("v2-publish-system.yml"),
    promote: file("v2-promote.yml"),
    pin: file("v2-pin.yml"),
  });
}

const V2_SOURCES = Object.freeze({
  legacy: Object.freeze({
    repository: GITHUB_REPOSITORY,
    repositoryId: GITHUB_REPOSITORY_ID,
    subjectPrefix: GITHUB_SUBJECT_PREFIX,
    ref: V2_REF,
    workflows: v2Workflows(GITHUB_REPOSITORY, V2_REF),
  }),
  builder: Object.freeze({
    repository: BUILDER_REPOSITORY,
    repositoryId: BUILDER_REPOSITORY_ID,
    subjectPrefix: BUILDER_SUBJECT_PREFIX,
    ref: BUILDER_REF,
    workflows: v2Workflows(BUILDER_REPOSITORY, BUILDER_REF),
  }),
});
const V2_MIRROR_PREFIX = "pin";
const V2_MIRROR_ROOT = "pin/freebsd-16-amd64";

const REQUEST_SCHEMA = "fsbuild.credential-request/v1";
const RESPONSE_SCHEMA = "fsbuild.temporary-r2-credentials/v1";
const CLOCK_TOLERANCE_SECONDS = 30;
const MAX_GITHUB_TOKEN_AGE_SECONDS = 10 * 60;
const JWKS_CACHE_MILLISECONDS = 60 * 1000;
const MAX_REQUEST_BYTES = 1024;
const MAX_TOKEN_BYTES = 16 * 1024;
const SHA_PATTERN = /^[0-9a-f]{40}$/;
const RUN_ID_PATTERN = /^[1-9][0-9]{0,19}$/;
const DEPLOYMENT_ID_PATTERN =
  /^[0-9a-f]{40}\.[1-9][0-9]{0,19}\.[1-9][0-9]{0,9}$/u;
const ROLE_DEFINITIONS = Object.freeze({
  "input-reader": {
    environments: ["build-coordinator"],
    workflow: "coordinator",
    actions: ["GetObject", "HeadObject"],
    ttlSeconds: 45 * 60,
    paths() {
      return [`${R2_PREFIX}/inputs/sha256/`];
    },
  },
  coordinator: {
    environments: ["build-coordinator"],
    workflow: "coordinator",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 45 * 60,
    prefixPaths() {
      return [`${R2_PREFIX}/state/generations/`];
    },
    objectPaths() {
      return [`${R2_PREFIX}/state/development-cycle.json`];
    },
  },
  // CopyObject: a build copies the packages it reuses from the previous
  // repository server-side; without it R2 answered 403 for every one and the
  // worker uploaded them all again from the build VM.
  //
  // The build VM receives this credential once, before it starts, and
  // publishes with it at the end. An emulated arm64 System build on a new
  // FreeBSD pin takes about 10 hours, so the credential must outlive the
  // longest build (runner-build.yml BUILD_TIMEOUT_SECONDS, 23.5 hours).
  "artifact-writer": {
    environments: ["build"],
    workflow: "artifact",
    actions: ["CopyObject", "GetObject", "HeadObject", "ListObjectsV2", "PutObject"],
    ttlSeconds: 24 * 60 * 60,
    paths() {
      return [
        `${R2_PREFIX}/inputs/sha256/`,
        `${R2_PREFIX}/artifacts/`,
      ];
    },
  },
  "pin-writer": {
    environments: ["pin"],
    workflow: "pin",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 345 * 60,
    paths() {
      return [`${R2_PREFIX}/inputs/sha256/`];
    },
  },
  // The frozen upstream mirror is a distinct artifact kind, so it gets its own
  // least-privilege role rather than borrowing artifact-writer's reach over
  // every artifact prefix or pin-writer's over every immutable input.
  "mirror-writer": {
    environments: ["build"],
    workflow: "mirror",
    actions: ["GetObject", "HeadObject", "ListObjectsV2", "PutObject"],
    ttlSeconds: 345 * 60,
    paths() {
      return [
        `${R2_PREFIX}/inputs/sha256/`,
        `${R2_PREFIX}/artifacts/mirror/`,
      ];
    },
  },
  "channel-writer": {
    environments: ["channel-publisher"],
    workflow: "channel",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 75 * 60,
    pathKind: "object",
    paths() {
      return [
        `${R2_PREFIX}/repos.manifest.json`,
        `${R2_PREFIX}/repos.amd64.manifest.json`,
        `${R2_PREFIX}/repos.aarch64.manifest.json`,
        `${R2_PREFIX}/releases/stable.json`,
        `${R2_PREFIX}/releases/devel.json`,
        `${R2_PREFIX}/releases/stable.amd64.json`,
        `${R2_PREFIX}/releases/devel.amd64.json`,
        `${R2_PREFIX}/releases/stable.arm64.json`,
        `${R2_PREFIX}/releases/devel.arm64.json`,
        `${R2_PREFIX}/releases/devel.multiarch.json`,
        `${R2_PREFIX}/releases/devel.notes.json`,
      ];
    },
  },
  "download-writer": {
    environments: ["channel-publisher"],
    workflow: "download",
    bucket: "downloads",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 75 * 60,
    paths() {
      return [`${R2_PREFIX}/releases/`];
    },
  },
  "retention-build-reader": {
    environments: ["retention"],
    workflow: "retention",
    actions: ["GetObject", "HeadObject", "ListObjectsV2"],
    ttlSeconds: 30 * 60,
    prefixPaths() {
      return [
        `${R2_PREFIX}/artifacts/`,
        `${R2_PREFIX}/inputs/sha256/`,
        `${R2_PREFIX}/smoke/broker/`,
      ];
    },
    objectPaths() {
      return [
        `${R2_PREFIX}/repos.manifest.json`,
        `${R2_PREFIX}/repos.amd64.manifest.json`,
        `${R2_PREFIX}/repos.aarch64.manifest.json`,
        `${R2_PREFIX}/releases/stable.json`,
        `${R2_PREFIX}/releases/devel.json`,
        `${R2_PREFIX}/releases/stable.amd64.json`,
        `${R2_PREFIX}/releases/devel.amd64.json`,
        `${R2_PREFIX}/releases/stable.arm64.json`,
        `${R2_PREFIX}/releases/devel.arm64.json`,
        `${R2_PREFIX}/releases/devel.multiarch.json`,
        `${R2_PREFIX}/state/retention.json`,
        `${R2_PREFIX}/state/development-cycle.json`,
      ];
    },
  },
  "retention-download-reader": {
    environments: ["retention"],
    workflow: "retention",
    bucket: "downloads",
    actions: ["GetObject", "HeadObject", "ListObjectsV2"],
    ttlSeconds: 30 * 60,
    paths() {
      return [
        `${R2_PREFIX}/releases/`,
        `${R2_PREFIX}/smoke/broker/`,
      ];
    },
  },
  "retention-build-deleter": {
    environments: ["retention"],
    workflow: "retention",
    actions: ["DeleteObjects"],
    ttlSeconds: 15 * 60,
    paths() {
      return [
        `${R2_PREFIX}/artifacts/`,
        `${R2_PREFIX}/inputs/sha256/`,
        `${R2_PREFIX}/smoke/broker/`,
      ];
    },
  },
  "retention-download-deleter": {
    environments: ["retention"],
    workflow: "retention",
    bucket: "downloads",
    actions: ["DeleteObjects"],
    ttlSeconds: 15 * 60,
    paths() {
      return [
        `${R2_PREFIX}/releases/devel/`,
        `${R2_PREFIX}/smoke/broker/`,
      ];
    },
  },
  "retention-state-writer": {
    environments: ["retention"],
    workflow: "retention",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 15 * 60,
    pathKind: "object",
    paths() {
      return [`${R2_PREFIX}/state/retention.json`];
    },
  },
  "broker-smoke": {
    environments: ["broker"],
    workflow: "broker",
    actions: ["HeadObject", "PutObject"],
    ttlSeconds: 15 * 60,
    pathKind: "object",
    paths(claims) {
      return [
        `${R2_PREFIX}/smoke/broker/${claims.sha}.json`,
      ];
    },
  },
  "download-smoke": {
    environments: ["broker"],
    workflow: "broker",
    bucket: "downloads",
    actions: ["HeadObject", "PutObject"],
    ttlSeconds: 15 * 60,
    pathKind: "object",
    paths(claims) {
      return [
        `${R2_PREFIX}/smoke/broker/${claims.sha}.json`,
      ];
    },
  },
  // The 2.0 publisher. A role without `ref` and `prefix` is a 1.x role, bound
  // to MAIN_REF and R2_PREFIX. R2 cannot make a session create-only, so the
  // publisher uploads everything but the channel document with a conditional
  // PUT. Neither role can list, delete, copy or upload multipart.
  "v2-package-writer": {
    ref: V2_REF,
    builder: true,
    prefix: V2_PREFIX,
    environments: ["publish-2.0"],
    workflow: "publish-2.0",
    bucket: "packages2",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 30 * 60,
    prefixPaths() {
      return [`${V2_PREFIX}/repositories/`];
    },
    objectPaths() {
      return [`${V2_PREFIX}/channels/devel.json`];
    },
  },
  // The Optional repository publisher writes immutable, fingerprinted
  // repositories under v2/optional/ and nothing else. Only its own reusable
  // workflow qualifies, not the system publish file.
  "v2-optional-writer": {
    ref: V2_REF,
    builder: true,
    prefix: V2_PREFIX,
    environments: ["publish-2.0"],
    workflow: "publish-2.0-optional",
    bucket: "packages2",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 30 * 60,
    paths() {
      return [`${V2_PREFIX}/optional/`];
    },
  },
  // The release publisher writes the immutable Base and System digest
  // repositories (v2/base/, v2/system/), the immutable signed release manifests
  // (v2/releases/), the trust root (v2/trust/root.json, replaced only when its
  // version is higher) and moves the test channel, each file with its .sig.
  // Only its own reusable workflow qualifies. It cannot move the devel channel:
  // only v2-promote-writer can, and only with the owner's signature (checked by
  // the workflow, which holds no promote key).
  "v2-system-writer": {
    ref: V2_REF,
    builder: true,
    prefix: V2_PREFIX,
    environments: ["publish-2.0"],
    workflow: "publish-2.0-system",
    bucket: "packages2",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 30 * 60,
    prefixPaths() {
      return [
        `${V2_PREFIX}/base/`,
        `${V2_PREFIX}/system/`,
        `${V2_PREFIX}/releases/`,
      ];
    },
    objectPaths() {
      return [
        `${V2_PREFIX}/channels/test.json`,
        `${V2_PREFIX}/channels/test.json.sig`,
        `${V2_PREFIX}/trust/root.json`,
        `${V2_PREFIX}/trust/root.json.sig`,
      ];
    },
  },
  // The promotion writes the devel channel file and its detached signature
  // and uploads nothing else. It reads test.json and the release manifest
  // through pkg2. Only v2-promote.yml, dispatched by hand on the 2.0 branch,
  // qualifies; the promote private key is never in GitHub.
  "v2-promote-writer": {
    ref: V2_REF,
    builder: true,
    prefix: V2_PREFIX,
    environments: ["publish-2.0"],
    workflow: "promote-2.0",
    bucket: "packages2",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 30 * 60,
    pathKind: "object",
    paths() {
      return [
        `${V2_PREFIX}/channels/devel.json`,
        `${V2_PREFIX}/channels/devel.json.sig`,
      ];
    },
  },
  // The FreeBSD base pin renewal keeps the pinned base package set in our own
  // R2 (pin/freebsd-16-amd64/): immutable sets/ (written once, pruned to the newest
  // three by the workflow), builder-image/, and the two pointer objects it
  // replaces. Only v2-pin.yml, dispatched on the 2.0 branch (by hand or by the
  // weekly stub on main), qualifies. It reaches nothing under v2/ or v1/.
  "v2-mirror-writer": {
    ref: V2_REF,
    builder: true,
    prefix: V2_MIRROR_PREFIX,
    environments: ["publish-2.0"],
    workflow: "mirror-2.0",
    bucket: "packages2",
    actions: ["GetObject", "HeadObject", "ListObjectsV2", "PutObject", "DeleteObjects"],
    ttlSeconds: 30 * 60,
    prefixPaths() {
      // staging/: only to delete the staged packages of a base set it prunes.
      return [`${V2_MIRROR_ROOT}/sets/`, `${V2_MIRROR_ROOT}/builder-image/`, `${V2_MIRROR_ROOT}/staging/`];
    },
    objectPaths() {
      return [`${V2_MIRROR_ROOT}/current.json`, `${V2_MIRROR_ROOT}/index.json`];
    },
  },
  // The 2.0 package farm stages every package the moment poudriere finishes it
  // (the farm job of v2-pin.yml, on the shared runner, environment stage-2.0),
  // so a run that stops - failed, cancelled, timed out or crashed - loses
  // nothing and the next run skips what is staged. Add and list only, below
  // pin/freebsd-16-amd64/staging/: no delete, no pointer, and nothing a build or
  // a device reads (they read only farms signed by the GitHub-hosted signing job).
  "v2-farm-stager": {
    ref: V2_REF,
    builder: true,
    builderOnly: true,
    prefix: V2_MIRROR_PREFIX,
    environments: ["stage-2.0"],
    workflow: "mirror-2.0",
    bucket: "packages2",
    actions: ["HeadObject", "ListObjectsV2", "PutObject"],
    ttlSeconds: 30 * 60,
    prefixPaths() {
      return [`${V2_MIRROR_ROOT}/staging/`];
    },
  },
  "v2-download-writer": {
    ref: V2_REF,
    builder: true,
    prefix: V2_PREFIX,
    environments: ["publish-2.0"],
    workflow: "publish-2.0",
    bucket: "downloads",
    actions: ["GetObject", "HeadObject", "PutObject"],
    ttlSeconds: 30 * 60,
    paths() {
      return [`${V2_PREFIX}/releases/devel/`];
    },
  },
});

const REQUIRED_CONFIGURATION = Object.freeze([
  "GITHUB_OIDC_AUDIENCE",
  "R2_ACCOUNT_ID",
  "R2_ENDPOINT",
  "R2_BUCKET",
  "R2_DOWNLOAD_BUCKET",
  "BROKER_DEPLOYMENT_ID",
  "R2_PARENT_ACCESS_KEY_ID",
  "R2_PARENT_SECRET_ACCESS_KEY",
]);

const encoder = new TextEncoder();

class BrokerError extends Error {
  constructor(status, code) {
    super(code);
    this.status = status;
    this.code = code;
  }
}

function jsonResponse(value, status = 200, extraHeaders = undefined) {
  const headers = new Headers(extraHeaders);
  headers.set("Cache-Control", "no-store");
  headers.set("Content-Type", "application/json; charset=utf-8");
  headers.set("X-Content-Type-Options", "nosniff");
  return new Response(`${JSON.stringify(value)}\n`, { status, headers });
}

function errorResponse(error) {
  if (error instanceof BrokerError) {
    return jsonResponse({ error: error.code }, error.status);
  }
  return jsonResponse({ error: "internal_error" }, 500);
}

function bytesToBinary(bytes) {
  let result = "";
  for (const byte of bytes) {
    result += String.fromCharCode(byte);
  }
  return result;
}

function encodeBase64Url(bytes) {
  return btoa(bytesToBinary(bytes))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/u, "");
}

function decodeBase64Url(value) {
  if (
    typeof value !== "string" ||
    value.length === 0 ||
    !/^[A-Za-z0-9_-]+$/u.test(value) ||
    value.length % 4 === 1
  ) {
    throw new BrokerError(401, "invalid_token");
  }
  const padding = "=".repeat((4 - (value.length % 4)) % 4);
  let decoded;
  try {
    decoded = atob(
      value.replaceAll("-", "+").replaceAll("_", "/") + padding,
    );
  } catch {
    throw new BrokerError(401, "invalid_token");
  }
  return Uint8Array.from(decoded, (character) => character.charCodeAt(0));
}

function decodeJsonSegment(value) {
  let parsed;
  try {
    parsed = JSON.parse(new TextDecoder().decode(decodeBase64Url(value)));
  } catch (error) {
    if (error instanceof BrokerError) {
      throw error;
    }
    throw new BrokerError(401, "invalid_token");
  }
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new BrokerError(401, "invalid_token");
  }
  return parsed;
}

function isNonemptyString(value) {
  return typeof value === "string" && value.trim() !== "";
}

function readConfiguration(env) {
  if (
    env === null ||
    typeof env !== "object" ||
    REQUIRED_CONFIGURATION.some((key) => !isNonemptyString(env[key]))
  ) {
    throw new BrokerError(503, "broker_unavailable");
  }

  if (!/^[0-9a-f]{32}$/u.test(env.R2_ACCOUNT_ID)) {
    throw new BrokerError(503, "broker_unavailable");
  }
  if (!DEPLOYMENT_ID_PATTERN.test(env.BROKER_DEPLOYMENT_ID)) {
    throw new BrokerError(503, "broker_unavailable");
  }
  if (
    !/^[0-9a-f]{32}$/u.test(env.R2_PARENT_ACCESS_KEY_ID) ||
    !/^[0-9a-f]{64}$/u.test(env.R2_PARENT_SECRET_ACCESS_KEY)
  ) {
    throw new BrokerError(503, "broker_unavailable");
  }
  const bucketPattern = /^[A-Za-z0-9][A-Za-z0-9._-]{1,126}[A-Za-z0-9]$/u;
  if (!bucketPattern.test(env.R2_BUCKET)
      || !bucketPattern.test(env.R2_DOWNLOAD_BUCKET)
      || env.R2_BUCKET === env.R2_DOWNLOAD_BUCKET) {
    throw new BrokerError(503, "broker_unavailable");
  }
  let endpoint;
  try {
    endpoint = new URL(env.R2_ENDPOINT);
  } catch {
    throw new BrokerError(503, "broker_unavailable");
  }
  if (
    env.GITHUB_OIDC_AUDIENCE !== GITHUB_AUDIENCE ||
    endpoint.protocol !== "https:" ||
    endpoint.username !== "" ||
    endpoint.password !== "" ||
    endpoint.pathname !== "/" ||
    endpoint.search !== "" ||
    endpoint.hash !== "" ||
    endpoint.origin !== env.R2_ENDPOINT ||
    endpoint.hostname !==
      `${env.R2_ACCOUNT_ID}.r2.cloudflarestorage.com`
  ) {
    throw new BrokerError(503, "broker_unavailable");
  }

  return {
    audience: GITHUB_AUDIENCE,
    accountId: env.R2_ACCOUNT_ID,
    endpoint: env.R2_ENDPOINT,
    endpointHost: endpoint.host,
    buildBucket: env.R2_BUCKET,
    downloadBucket: env.R2_DOWNLOAD_BUCKET,
    // Deliberately not part of REQUIRED_CONFIGURATION: a missing or wrong
    // value disables the 2.0 package role only, never 1.x or the health check.
    packages2Bucket:
      isNonemptyString(env.R2_PKG2_BUCKET) &&
      bucketPattern.test(env.R2_PKG2_BUCKET) &&
      env.R2_PKG2_BUCKET !== env.R2_BUCKET &&
      env.R2_PKG2_BUCKET !== env.R2_DOWNLOAD_BUCKET
        ? env.R2_PKG2_BUCKET
        : undefined,
    deploymentId: env.BROKER_DEPLOYMENT_ID,
    parent: {
      accessKeyId: env.R2_PARENT_ACCESS_KEY_ID,
      secretAccessKey: env.R2_PARENT_SECRET_ACCESS_KEY,
    },
  };
}

async function parseCredentialRequest(request) {
  const contentType = request.headers.get("Content-Type") ?? "";
  if (contentType.split(";", 1)[0].trim().toLowerCase() !== "application/json") {
    throw new BrokerError(415, "unsupported_media_type");
  }
  const contentLength = request.headers.get("Content-Length");
  if (
    contentLength !== null &&
    (!/^[0-9]+$/u.test(contentLength) ||
      Number(contentLength) > MAX_REQUEST_BYTES)
  ) {
    throw new BrokerError(413, "request_too_large");
  }

  if (request.body === null) {
    throw new BrokerError(400, "invalid_request");
  }
  const reader = request.body.getReader();
  const chunks = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    size += value.byteLength;
    if (size > MAX_REQUEST_BYTES) {
      await reader.cancel();
      throw new BrokerError(413, "request_too_large");
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  let body;
  try {
    body = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    throw new BrokerError(400, "invalid_request");
  }

  let value;
  try {
    value = JSON.parse(body);
  } catch {
    throw new BrokerError(400, "invalid_request");
  }
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    throw new BrokerError(400, "invalid_request");
  }
  const keys = Object.keys(value).sort();
  if (
    keys.length !== 2 ||
    keys[0] !== "role" ||
    keys[1] !== "schema_version" ||
    value.schema_version !== REQUEST_SCHEMA ||
    typeof value.role !== "string" ||
    !Object.hasOwn(ROLE_DEFINITIONS, value.role)
  ) {
    throw new BrokerError(400, "invalid_request");
  }
  return value;
}

function bearerToken(request) {
  const authorization = request.headers.get("Authorization");
  if (authorization === null || !authorization.startsWith("Bearer ")) {
    throw new BrokerError(401, "invalid_token");
  }
  const token = authorization.slice("Bearer ".length);
  if (
    token.length === 0 ||
    token.length > MAX_TOKEN_BYTES ||
    token.includes(" ")
  ) {
    throw new BrokerError(401, "invalid_token");
  }
  return token;
}

function validJwks(value) {
  return (
    value !== null &&
    typeof value === "object" &&
    !Array.isArray(value) &&
    Array.isArray(value.keys) &&
    value.keys.length > 0 &&
    value.keys.length <= 32
  );
}

function githubKey(keys, kid) {
  const matches = keys.filter(
    (key) =>
      key !== null &&
      typeof key === "object" &&
      !Array.isArray(key) &&
      key.kid === kid &&
      key.kty === "RSA" &&
      key.use === "sig" &&
      key.alg === "RS256" &&
      isNonemptyString(key.n) &&
      isNonemptyString(key.e),
  );
  if (matches.length !== 1) {
    return undefined;
  }
  return matches[0];
}

function integerClaim(payload, name) {
  const value = payload[name];
  if (!Number.isSafeInteger(value)) {
    throw new BrokerError(401, "invalid_token");
  }
  return value;
}

function validateStandardClaims(payload, audience, nowSeconds) {
  const issuedAt = integerClaim(payload, "iat");
  const notBefore = integerClaim(payload, "nbf");
  const expiresAt = integerClaim(payload, "exp");
  if (
    payload.iss !== GITHUB_ISSUER ||
    payload.aud !== audience ||
    !isNonemptyString(payload.jti) ||
    notBefore > nowSeconds + CLOCK_TOLERANCE_SECONDS ||
    expiresAt <= nowSeconds - CLOCK_TOLERANCE_SECONDS ||
    issuedAt > nowSeconds + CLOCK_TOLERANCE_SECONDS ||
    issuedAt < nowSeconds - MAX_GITHUB_TOKEN_AGE_SECONDS ||
    expiresAt <= issuedAt
  ) {
    throw new BrokerError(401, "invalid_token");
  }
}

function directJobWorkflow(claims, workflow) {
  const noJobWorkflow =
    (claims.job_workflow_ref === undefined ||
      claims.job_workflow_ref === "") &&
    (claims.job_workflow_sha === undefined ||
      claims.job_workflow_sha === "");
  const matchingJobWorkflow =
    claims.job_workflow_ref === workflow &&
    claims.job_workflow_sha === claims.workflow_sha &&
    SHA_PATTERN.test(claims.job_workflow_sha ?? "");
  return noJobWorkflow || matchingJobWorkflow;
}

function directWorkflow(claims, workflow, events) {
  return (
    claims.workflow_ref === workflow &&
    directJobWorkflow(claims, workflow) &&
    events.includes(claims.event_name)
  );
}

function buildEntryEvent(claims) {
  return (
    ["workflow_dispatch", "schedule"].includes(claims.event_name) ||
    (claims.workflow_ref === PACKAGES_WORKFLOW &&
      claims.event_name === "workflow_run")
  );
}

function entryWorkflow(claims) {
  return (
    BUILD_ENTRY_WORKFLOWS.includes(claims.workflow_ref) &&
    directJobWorkflow(claims, claims.workflow_ref) &&
    buildEntryEvent(claims)
  );
}

function arm64ReusableWorkflow(claims, workflows) {
  return (
    claims.workflow_ref === ARM64_EXPERIMENTAL_WORKFLOW &&
    claims.event_name === "workflow_dispatch" &&
    workflows.includes(claims.job_workflow_ref) &&
    SHA_PATTERN.test(claims.job_workflow_sha ?? "") &&
    claims.job_workflow_sha === claims.workflow_sha
  );
}

// A manually dispatched Stable release on protected main may use the reusable
// workflows it is built from (the component farm, and Release for images and
// publication). Nothing else is reachable through it, and a Development
// orchestrator gets none of this.
function stableReusableWorkflow(claims, workflows) {
  return (
    claims.workflow_ref === STABLE_WORKFLOW &&
    claims.event_name === "workflow_dispatch" &&
    workflows.includes(claims.job_workflow_ref) &&
    SHA_PATTERN.test(claims.job_workflow_sha ?? "") &&
    claims.job_workflow_sha === claims.workflow_sha
  );
}

function coordinatorWorkflow(claims) {
  return (
    (claims.workflow_ref === MULTIARCH_WORKFLOW &&
      [COMPONENT_FARM_WORKFLOW, RELEASE_WORKFLOW].includes(claims.job_workflow_ref) &&
      ["workflow_dispatch", "schedule"].includes(claims.event_name) &&
      SHA_PATTERN.test(claims.job_workflow_sha ?? "") &&
      claims.job_workflow_sha === claims.workflow_sha) ||
    entryWorkflow(claims) ||
    directWorkflow(claims, RELEASE_WORKFLOW, ["workflow_run"]) ||
    qualifiedArchitectureWorkflow(claims) ||
    arm64ReusableWorkflow(claims, [SYSTEM_WORKFLOW, PACKAGES_WORKFLOW, RELEASE_WORKFLOW]) ||
    stableReusableWorkflow(claims, [COMPONENT_FARM_WORKFLOW, RELEASE_WORKFLOW])
  );
}

function qualifiedArchitectureWorkflow(claims) {
  return (
    claims.workflow_ref === MULTIARCH_WORKFLOW &&
    claims.job_workflow_ref === QUALIFIED_PUBLISH_WORKFLOW &&
    ["workflow_dispatch", "schedule"].includes(claims.event_name) &&
    SHA_PATTERN.test(claims.job_workflow_sha ?? "") &&
    claims.job_workflow_sha === claims.workflow_sha
  );
}

function channelWorkflow(claims) {
  return (
    entryWorkflow(claims) ||
    directWorkflow(claims, RELEASE_WORKFLOW, ["workflow_run"]) ||
    directWorkflow(claims, MULTIARCH_PUBLISH_WORKFLOW, ["workflow_run"]) ||
    qualifiedArchitectureWorkflow(claims) ||
    arm64ReusableWorkflow(claims, [SYSTEM_WORKFLOW, PACKAGES_WORKFLOW, RELEASE_WORKFLOW]) ||
    stableReusableWorkflow(claims, [RELEASE_WORKFLOW])
  );
}

function downloadWorkflow(claims) {
  return (
    directWorkflow(claims, RELEASE_WORKFLOW, [
      "workflow_dispatch",
      "workflow_run",
    ]) ||
    directWorkflow(claims, STABLE_WORKFLOW, ["workflow_dispatch"]) ||
    directWorkflow(claims, MULTIARCH_PUBLISH_WORKFLOW, ["workflow_run"]) ||
    qualifiedArchitectureWorkflow(claims) ||
    arm64ReusableWorkflow(claims, [RELEASE_WORKFLOW]) ||
    stableReusableWorkflow(claims, [RELEASE_WORKFLOW])
  );
}

function artifactWorkflow(claims) {
  const artifactEntryEvent =
    buildEntryEvent(claims) ||
    (claims.workflow_ref === RELEASE_WORKFLOW &&
      claims.event_name === "workflow_run");
  return (
    BUILD_ENTRY_WORKFLOWS.includes(claims.workflow_ref) &&
    claims.job_workflow_ref === RUNNER_BUILD_WORKFLOW &&
    SHA_PATTERN.test(claims.job_workflow_sha ?? "") &&
    claims.job_workflow_sha === claims.workflow_sha &&
    artifactEntryEvent
  );
}

// Only the reusable publish file, called by a manually dispatched 2.0 build of
// the same commit. A job written in the build workflow itself has that
// workflow as its job_workflow_ref and gets nothing.
function v2PublishWorkflow(claims, source, reusable = "publish") {
  return (
    claims.workflow_ref === source.workflows.build &&
    claims.job_workflow_ref === source.workflows[reusable] &&
    claims.event_name === "workflow_dispatch" &&
    SHA_PATTERN.test(claims.job_workflow_sha ?? "") &&
    claims.job_workflow_sha === claims.workflow_sha
  );
}

function authorizedWorkflow(claims, kind, source = V2_SOURCES.legacy) {
  switch (kind) {
    case "coordinator":
      return coordinatorWorkflow(claims);
    case "entry":
      return entryWorkflow(claims);
    case "channel":
      return channelWorkflow(claims);
    case "artifact":
      return artifactWorkflow(claims);
    case "pin":
      return directWorkflow(claims, PIN_WORKFLOW, ["workflow_dispatch", "schedule"]) ||
        (claims.workflow_ref === PIN_WORKFLOW &&
          claims.job_workflow_ref === PIN_TARGET_WORKFLOW &&
          ["workflow_dispatch", "schedule"].includes(claims.event_name));
    case "release":
      return directWorkflow(claims, RELEASE_WORKFLOW, [
        "workflow_dispatch",
        "schedule",
      ]);
    case "download":
      return downloadWorkflow(claims);
    case "broker":
      return directWorkflow(claims, BROKER_WORKFLOW, [
        "push",
        "workflow_dispatch",
      ]);
    case "retention":
      return directWorkflow(claims, RETENTION_WORKFLOW, [
        "schedule",
        "workflow_dispatch",
      ]);
    case "mirror":
      return directWorkflow(claims, MIRROR_WORKFLOW, ["workflow_dispatch"]);
    case "publish-2.0":
      return v2PublishWorkflow(claims, source);
    case "publish-2.0-optional":
      return v2PublishWorkflow(claims, source, "publishOptional");
    case "publish-2.0-system":
      return v2PublishWorkflow(claims, source, "publishSystem");
    case "mirror-2.0":
      return directWorkflow(claims, source.workflows.pin, ["workflow_dispatch"]);
    case "promote-2.0":
      return directWorkflow(claims, source.workflows.promote, ["workflow_dispatch"]);
    default:
      return false;
  }
}

function authorizeRole(claims, role) {
  const definition = ROLE_DEFINITIONS[role];
  const expectedRunners = role === "artifact-writer"
    ? ["github-hosted", "self-hosted"]
    : role === "pin-writer"
      ? ["github-hosted", "self-hosted"]
      : role === "v2-farm-stager"
        ? ["self-hosted"]
        : ["github-hosted"];
  // Only a role marked `builder` has a second home; its binding then is that
  // repository's main branch and its own workflow files, nothing mixed.
  const fromBuilder = definition.builder === true &&
    claims.repository === BUILDER_REPOSITORY;
  const source = fromBuilder ? V2_SOURCES.builder : undefined;
  const repository = source?.repository ?? GITHUB_REPOSITORY;
  const repositoryId = source?.repositoryId ?? GITHUB_REPOSITORY_ID;
  const subjectPrefix = source?.subjectPrefix ?? GITHUB_SUBJECT_PREFIX;
  const boundRef = source?.ref ?? definition.ref ?? MAIN_REF;
  if (
    (definition.builderOnly === true && !fromBuilder) ||
    claims.repository !== repository ||
    claims.repository_id !== repositoryId ||
    claims.repository_owner_id !== GITHUB_REPOSITORY_OWNER_ID ||
    claims.repository_visibility !== "public" ||
    claims.ref !== boundRef ||
    claims.ref_type !== "branch" ||
    claims.ref_protected !== "true" ||
    !expectedRunners.includes(claims.runner_environment) ||
    !RUN_ID_PATTERN.test(claims.run_id ?? "") ||
    !SHA_PATTERN.test(claims.sha ?? "") ||
    !SHA_PATTERN.test(claims.workflow_sha ?? "") ||
    !definition.environments.includes(claims.environment) ||
    claims.sub !== `${subjectPrefix}:environment:${claims.environment}` ||
    !authorizedWorkflow(claims, definition.workflow, source ?? V2_SOURCES.legacy)
  ) {
    throw new BrokerError(403, "access_denied");
  }

  const paths = definition.paths?.(claims) ?? [];
  const prefixPaths = definition.prefixPaths?.(claims) ??
    (definition.pathKind === "object" ? [] : paths);
  const objectPaths = definition.objectPaths?.(claims) ??
    (definition.pathKind === "object" ? paths : []);
  return {
    bucket: definition.bucket ?? "build",
    prefix: definition.prefix ?? R2_PREFIX,
    actions: [...definition.actions],
    prefixPaths,
    objectPaths,
    ttlSeconds: definition.ttlSeconds,
  };
}

async function importGithubKey(jwk) {
  try {
    return await crypto.subtle.importKey(
      "jwk",
      jwk,
      { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
      false,
      ["verify"],
    );
  } catch {
    throw new BrokerError(401, "invalid_token");
  }
}

function createGithubVerifier(fetchImpl, now) {
  let cachedKeys;
  let cacheExpiresAt = 0;
  let pendingFetch;

  async function fetchKeys(force) {
    const currentTime = now();
    // A fresh cache also rate-limits attacker-controlled unknown key IDs.
    // A genuine GitHub key rotation waits at most this short cache interval.
    if (cachedKeys !== undefined && currentTime < cacheExpiresAt) {
      return cachedKeys;
    }
    if (!force && pendingFetch !== undefined) {
      return pendingFetch;
    }

    const operation = (async () => {
      let response;
      try {
        response = await fetchImpl(GITHUB_JWKS_URL, {
          headers: { Accept: "application/json" },
        });
      } catch {
        throw new BrokerError(503, "identity_provider_unavailable");
      }
      if (!response.ok) {
        throw new BrokerError(503, "identity_provider_unavailable");
      }
      let body;
      try {
        body = await response.json();
      } catch {
        throw new BrokerError(503, "identity_provider_unavailable");
      }
      if (!validJwks(body)) {
        throw new BrokerError(503, "identity_provider_unavailable");
      }
      cachedKeys = body.keys;
      cacheExpiresAt = now() + JWKS_CACHE_MILLISECONDS;
      return cachedKeys;
    })();

    if (!force) {
      pendingFetch = operation;
    }
    try {
      return await operation;
    } finally {
      if (pendingFetch === operation) {
        pendingFetch = undefined;
      }
    }
  }

  return async function verifyGithubToken(token, audience) {
    const segments = token.split(".");
    if (segments.length !== 3) {
      throw new BrokerError(401, "invalid_token");
    }
    const header = decodeJsonSegment(segments[0]);
    const payload = decodeJsonSegment(segments[1]);
    if (
      header.alg !== "RS256" ||
      header.typ !== "JWT" ||
      !isNonemptyString(header.kid)
    ) {
      throw new BrokerError(401, "invalid_token");
    }

    let keys = await fetchKeys(false);
    let jwk = githubKey(keys, header.kid);
    if (jwk === undefined) {
      keys = await fetchKeys(true);
      jwk = githubKey(keys, header.kid);
    }
    if (jwk === undefined) {
      throw new BrokerError(401, "invalid_token");
    }

    const key = await importGithubKey(jwk);
    let verified;
    try {
      verified = await crypto.subtle.verify(
        "RSASSA-PKCS1-v1_5",
        key,
        decodeBase64Url(segments[2]),
        encoder.encode(`${segments[0]}.${segments[1]}`),
      );
    } catch {
      throw new BrokerError(401, "invalid_token");
    }
    if (!verified) {
      throw new BrokerError(401, "invalid_token");
    }

    validateStandardClaims(
      payload,
      audience,
      Math.floor(now() / 1000),
    );
    return payload;
  };
}

async function hmacSha256(keyText, value) {
  const key = await crypto.subtle.importKey(
    "raw",
    encoder.encode(keyText),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  return new Uint8Array(
    await crypto.subtle.sign("HMAC", key, encoder.encode(value)),
  );
}

function hexadecimal(bytes) {
  return [...bytes]
    .map((value) => value.toString(16).padStart(2, "0"))
    .join("");
}

async function createR2Credentials(configuration, policy, now) {
  const nowSeconds = Math.floor(now() / 1000);
  const expiresAt = nowSeconds + policy.ttlSeconds;
  const parent = configuration.parent;
  const bucket = {
    build: configuration.buildBucket,
    downloads: configuration.downloadBucket,
    packages2: configuration.packages2Bucket,
  }[policy.bucket];
  if (bucket === undefined) {
    throw new BrokerError(503, "broker_unavailable");
  }
  const header = {
    alg: "HS256",
    typ: "JWT",
  };
  const payload = {
    bucket,
    actions: policy.actions,
    paths: {
      prefixPaths: policy.prefixPaths,
      objectPaths: policy.objectPaths,
    },
    sub: configuration.accountId,
    iss: parent.accessKeyId,
    aud: configuration.endpointHost,
    iat: nowSeconds,
    exp: expiresAt,
  };
  const encodedHeader = encodeBase64Url(
    encoder.encode(JSON.stringify(header)),
  );
  const encodedPayload = encodeBase64Url(
    encoder.encode(JSON.stringify(payload)),
  );
  const signingInput = `${encodedHeader}.${encodedPayload}`;
  const signature = await hmacSha256(
    parent.secretAccessKey,
    signingInput,
  );
  const jwt = `${signingInput}.${encodeBase64Url(signature)}`;
  const digest = new Uint8Array(
    await crypto.subtle.digest("SHA-256", encoder.encode(jwt)),
  );

  return {
    schema_version: RESPONSE_SCHEMA,
    access_key_id: parent.accessKeyId,
    secret_access_key: hexadecimal(digest),
    session_token: btoa(`jwt/${jwt}`),
    endpoint: configuration.endpoint,
    region: REGION,
    bucket,
    prefix: policy.prefix,
    expires_at: new Date(expiresAt * 1000).toISOString(),
  };
}

export function createBroker(options = {}) {
  const fetchImpl = options.fetch ?? globalThis.fetch;
  const now = options.now ?? Date.now;
  if (typeof fetchImpl !== "function" || typeof now !== "function") {
    throw new TypeError("fetch and now must be functions");
  }
  const verifyGithubToken = createGithubVerifier(fetchImpl, now);

  return {
    async fetch(request, env) {
      const url = new URL(request.url);

      if (url.pathname === "/healthz") {
        const requestedDeployment = url.searchParams.get("deployment_id");
        const validHealthQuery =
          url.search === "" ||
          (
            [...url.searchParams.keys()].length === 1 &&
            url.searchParams.has("deployment_id") &&
            isNonemptyString(requestedDeployment)
          );
        if (!validHealthQuery) {
          return jsonResponse({ error: "not_found" }, 404);
        }
        if (request.method !== "GET") {
          return jsonResponse(
            { error: "method_not_allowed" },
            405,
            { Allow: "GET" },
          );
        }
        try {
          const configuration = readConfiguration(env);
          if (
            requestedDeployment !== null &&
            requestedDeployment !== configuration.deploymentId
          ) {
            return jsonResponse({ status: "unavailable" }, 503);
          }
          return jsonResponse({
            status: "ok",
            deployment_id: configuration.deploymentId,
          });
        } catch {
          return jsonResponse({ status: "unavailable" }, 503);
        }
      }

      if (url.pathname !== "/v1/credentials" || url.search !== "") {
        return jsonResponse({ error: "not_found" }, 404);
      }
      if (request.method !== "POST") {
        return jsonResponse(
          { error: "method_not_allowed" },
          405,
          { Allow: "POST" },
        );
      }

      try {
        const configuration = readConfiguration(env);
        const credentialRequest = await parseCredentialRequest(request);
        const claims = await verifyGithubToken(
          bearerToken(request),
          configuration.audience,
        );
        const policy = authorizeRole(claims, credentialRequest.role);
        const credentials = await createR2Credentials(
          configuration,
          policy,
          now,
        );
        return jsonResponse(credentials);
      } catch (error) {
        return errorResponse(error);
      }
    },
  };
}

export const protocol = Object.freeze({
  githubIssuer: GITHUB_ISSUER,
  githubJwksUrl: GITHUB_JWKS_URL,
  githubRepository: GITHUB_REPOSITORY,
  githubRepositoryId: GITHUB_REPOSITORY_ID,
  githubRepositoryOwnerId: GITHUB_REPOSITORY_OWNER_ID,
  githubSubjectPrefix: GITHUB_SUBJECT_PREFIX,
  builderRepository: BUILDER_REPOSITORY,
  builderRepositoryId: BUILDER_REPOSITORY_ID,
  builderSubjectPrefix: BUILDER_SUBJECT_PREFIX,
  builderRef: BUILDER_REF,
  builderWorkflows: V2_SOURCES.builder.workflows,
  githubAudience: GITHUB_AUDIENCE,
  requestSchema: REQUEST_SCHEMA,
  responseSchema: RESPONSE_SCHEMA,
  r2Prefix: R2_PREFIX,
  v2Prefix: V2_PREFIX,
  region: REGION,
  roles: ROLE_DEFINITIONS,
  workflows: Object.freeze({
    multiarch: MULTIARCH_WORKFLOW,
    componentFarm: COMPONENT_FARM_WORKFLOW,
    multiarchPublish: MULTIARCH_PUBLISH_WORKFLOW,
    qualifiedPublish: QUALIFIED_PUBLISH_WORKFLOW,
    arm64Experimental: ARM64_EXPERIMENTAL_WORKFLOW,
    system: SYSTEM_WORKFLOW,
    packages: PACKAGES_WORKFLOW,
    runnerBuild: RUNNER_BUILD_WORKFLOW,
    stable: STABLE_WORKFLOW,
    pin: PIN_WORKFLOW,
    pinTarget: PIN_TARGET_WORKFLOW,
    mirror: MIRROR_WORKFLOW,
    release: RELEASE_WORKFLOW,
    broker: BROKER_WORKFLOW,
    retention: RETENTION_WORKFLOW,
    v2Build: V2_BUILD_WORKFLOW,
    v2Publish: V2_PUBLISH_WORKFLOW,
    v2PublishOptional: V2_PUBLISH_OPTIONAL_WORKFLOW,
    v2PublishSystem: V2_PUBLISH_SYSTEM_WORKFLOW,
    v2Promote: V2_PROMOTE_WORKFLOW,
    v2Pin: V2_PIN_WORKFLOW,
  }),
});

export default createBroker();
