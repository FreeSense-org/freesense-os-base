import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { createBroker, protocol } from "../src/index.js";

const contract = JSON.parse(
  readFileSync(new URL("../protocol-contract.json", import.meta.url), "utf8"),
);
const releaseWorkflow = readFileSync(
  new URL("../../.github/workflows/release.yml", import.meta.url),
  "utf8",
);
const NOW = Date.parse("2026-07-21T12:00:00.000Z");
const NOW_SECONDS = Math.floor(NOW / 1000);
const ACCOUNT_ID = "0123456789abcdef0123456789abcdef";
const ACCESS_KEY = "1".repeat(32);
const SECRET_KEY = "2".repeat(64);
const AUDIENCE = protocol.githubAudience;
const ENDPOINT = `https://${ACCOUNT_ID}.r2.cloudflarestorage.com`;
const BUCKET = "freesense-builds";
const DOWNLOAD_BUCKET = "freesense-downloads";
const DEPLOYMENT = `${"d".repeat(40)}.123456789.1`;
const KID = "test-key";
const encoder = new TextEncoder();
const decoder = new TextDecoder();

const env = Object.freeze({
  GITHUB_OIDC_AUDIENCE: AUDIENCE,
  R2_ACCOUNT_ID: ACCOUNT_ID,
  R2_ENDPOINT: ENDPOINT,
  R2_BUCKET: BUCKET,
  R2_DOWNLOAD_BUCKET: DOWNLOAD_BUCKET,
  BROKER_DEPLOYMENT_ID: DEPLOYMENT,
  R2_PARENT_ACCESS_KEY_ID: ACCESS_KEY,
  R2_PARENT_SECRET_ACCESS_KEY: SECRET_KEY,
});

const keyPair = await crypto.subtle.generateKey(
  {
    name: "RSASSA-PKCS1-v1_5",
    modulusLength: 2048,
    publicExponent: new Uint8Array([1, 0, 1]),
    hash: "SHA-256",
  },
  true,
  ["sign", "verify"],
);
const publicJwk = {
  ...(await crypto.subtle.exportKey("jwk", keyPair.publicKey)),
  kid: KID,
  use: "sig",
  alg: "RS256",
};

function binary(bytes) {
  return String.fromCharCode(...bytes);
}

function b64url(bytes) {
  return btoa(binary(bytes))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/u, "");
}

function decodeB64url(value) {
  const padding = "=".repeat((4 - (value.length % 4)) % 4);
  return Uint8Array.from(
    atob(value.replaceAll("-", "+").replaceAll("_", "/") + padding),
    (character) => character.charCodeAt(0),
  );
}

function segment(value) {
  return b64url(encoder.encode(JSON.stringify(value)));
}

function claimsFor(role, overrides = {}) {
  const common = {
    iss: protocol.githubIssuer,
    aud: AUDIENCE,
    iat: NOW_SECONDS,
    nbf: NOW_SECONDS - 30,
    exp: NOW_SECONDS + 300,
    jti: "11111111-2222-4333-8444-555555555555",
    repository: protocol.githubRepository,
    repository_id: protocol.githubRepositoryId,
    repository_owner_id: protocol.githubRepositoryOwnerId,
    repository_visibility: "public",
    ref: "refs/heads/main",
    ref_type: "branch",
    ref_protected: "true",
    runner_environment: "github-hosted",
    run_id: "123456789",
    run_number: "17",
    run_attempt: "1",
    sha: "a".repeat(40),
    workflow_sha: "b".repeat(40),
    event_name: "schedule",
  };
  const variants = {
    "input-reader": {
      environment: "build-coordinator",
      workflow_ref: protocol.workflows.multiarch,
      job_workflow_ref: protocol.workflows.multiarch,
      job_workflow_sha: "b".repeat(40),
    },
    coordinator: {
      environment: "build-coordinator",
      workflow_ref: protocol.workflows.system,
      job_workflow_ref: protocol.workflows.system,
      job_workflow_sha: "b".repeat(40),
    },
    "mirror-writer": {
      environment: "build",
      workflow_ref: protocol.workflows.mirror,
      job_workflow_ref: protocol.workflows.mirror,
      job_workflow_sha: "b".repeat(40),
      event_name: "workflow_dispatch",
    },
    "artifact-writer": {
      environment: "build",
      runner_environment: "self-hosted",
      workflow_ref: protocol.workflows.system,
      job_workflow_ref: protocol.workflows.runnerBuild,
      job_workflow_sha: "b".repeat(40),
    },
    "pin-writer": {
      environment: "pin",
      runner_environment: "self-hosted",
      workflow_ref: protocol.workflows.pin,
      job_workflow_ref: protocol.workflows.pin,
      job_workflow_sha: "b".repeat(40),
    },
    "channel-writer": {
      environment: "channel-publisher",
      workflow_ref: protocol.workflows.packages,
      job_workflow_ref: protocol.workflows.packages,
      job_workflow_sha: "b".repeat(40),
    },
    "download-writer": {
      environment: "channel-publisher",
      workflow_ref: protocol.workflows.release,
      job_workflow_ref: protocol.workflows.release,
      job_workflow_sha: "b".repeat(40),
      event_name: "workflow_run",
    },
    "retention-build-reader": {
      environment: "retention",
      workflow_ref: protocol.workflows.retention,
      job_workflow_ref: protocol.workflows.retention,
      job_workflow_sha: "b".repeat(40),
    },
    "retention-build-deleter": {
      environment: "retention",
      workflow_ref: protocol.workflows.retention,
      job_workflow_ref: protocol.workflows.retention,
      job_workflow_sha: "b".repeat(40),
    },
    "retention-download-reader": {
      environment: "retention",
      workflow_ref: protocol.workflows.retention,
      job_workflow_ref: protocol.workflows.retention,
      job_workflow_sha: "b".repeat(40),
    },
    "retention-download-deleter": {
      environment: "retention",
      workflow_ref: protocol.workflows.retention,
      job_workflow_ref: protocol.workflows.retention,
      job_workflow_sha: "b".repeat(40),
    },
    "retention-state-writer": {
      environment: "retention",
      workflow_ref: protocol.workflows.retention,
      job_workflow_ref: protocol.workflows.retention,
      job_workflow_sha: "b".repeat(40),
    },
    "broker-smoke": {
      environment: "broker",
      workflow_ref: protocol.workflows.broker,
      job_workflow_ref: protocol.workflows.broker,
      job_workflow_sha: "b".repeat(40),
      event_name: "push",
    },
    "download-smoke": {
      environment: "broker",
      workflow_ref: protocol.workflows.broker,
      job_workflow_ref: protocol.workflows.broker,
      job_workflow_sha: "b".repeat(40),
      event_name: "push",
    },
  };
  const claims = { ...common, ...variants[role], ...overrides };
  claims.sub =
    overrides.sub ??
    `${protocol.githubSubjectPrefix}:environment:${claims.environment}`;
  return claims;
}

async function tokenFor(claims, { kid = KID, key = keyPair.privateKey } = {}) {
  const header = segment({ alg: "RS256", typ: "JWT", kid });
  const payload = segment(claims);
  const input = `${header}.${payload}`;
  const signature = await crypto.subtle.sign(
    "RSASSA-PKCS1-v1_5",
    key,
    encoder.encode(input),
  );
  return `${input}.${b64url(new Uint8Array(signature))}`;
}

function harness(keys = [publicJwk]) {
  return createBroker({
    now: () => NOW,
    fetch: async (url) => {
      assert.equal(url, protocol.githubJwksUrl);
      return new Response(JSON.stringify({ keys }), {
        headers: { "Content-Type": "application/json" },
      });
    },
  });
}

async function request(role, claims = claimsFor(role), tokenOptions, environment = env) {
  const bearer = await tokenFor(claims, tokenOptions);
  return harness().fetch(
    new Request("https://broker.example/v1/credentials", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${bearer}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        schema_version: protocol.requestSchema,
        role,
      }),
    }),
    environment,
  );
}

function decodeSession(value) {
  const encoded = atob(value);
  assert.match(encoded, /^jwt\//u);
  const parts = encoded.slice(4).split(".");
  assert.equal(parts.length, 3);
  return JSON.parse(decoder.decode(decodeB64url(parts[1])));
}

describe("multiarch identity boundaries", () => {
  it("grants the ARM probe read-only input access", async () => {
    const response = await request("input-reader");
    assert.equal(response.status, 200);
    const session = decodeSession((await response.json()).session_token);
    assert.deepEqual(session.paths.prefixPaths, ["v1/inputs/sha256/"]);
    assert.deepEqual(session.actions, ["GetObject", "HeadObject"]);
  });
  it("allows generation reservation from the nested component farm", async () => {
    const claims = claimsFor("coordinator", {
      workflow_ref: protocol.workflows.multiarch,
      job_workflow_ref: protocol.workflows.componentFarm,
    });
    assert.equal((await request("coordinator", claims)).status, 200);
    assert.equal((await request("coordinator", { ...claims, job_workflow_sha: "c".repeat(40) })).status, 403);
    assert.equal((await request("coordinator", { ...claims, event_name: "pull_request" })).status, 403);
  });
  it("grants the mirror only its own artifact prefix", async () => {
    const response = await request("mirror-writer");
    assert.equal(response.status, 200);
    const session = decodeSession((await response.json()).session_token);
    assert.deepEqual(session.paths.prefixPaths, [
      "v1/inputs/sha256/",
      "v1/artifacts/mirror/",
    ]);
    // Deliberately narrower than artifact-writer, which reaches every artifact
    // prefix, and than pin-writer, which owns every immutable input.
    assert.ok(!session.paths.prefixPaths.includes("v1/artifacts/"));
  });
  it("refuses mirror writes from any other workflow or trigger", async () => {
    for (const workflow of [protocol.workflows.pin, protocol.workflows.system,
      protocol.workflows.multiarch]) {
      assert.equal((await request("mirror-writer", claimsFor("mirror-writer", {
        workflow_ref: workflow, job_workflow_ref: workflow,
      }))).status, 403);
    }
    assert.equal((await request("mirror-writer", claimsFor("mirror-writer", {
      event_name: "schedule",
    }))).status, 403);
    assert.equal((await request("mirror-writer", claimsFor("mirror-writer", {
      environment: "pin",
    }))).status, 403);
  });
  it("refuses other roles to the mirror workflow", async () => {
    for (const role of ["pin-writer", "artifact-writer", "channel-writer"]) {
      assert.equal((await request(role, claimsFor(role, {
        workflow_ref: protocol.workflows.mirror,
        job_workflow_ref: protocol.workflows.mirror,
      }))).status, 403);
    }
  });
  it("does not grant channel writes to component or image subworkflows", async () => {
    for (const workflow of [protocol.workflows.componentFarm, protocol.workflows.release]) {
      assert.equal((await request("channel-writer", claimsFor("channel-writer", {
        workflow_ref: protocol.workflows.multiarch, job_workflow_ref: workflow,
      }))).status, 403);
    }
  });
  it("allows native and fallback build jobs under the same protected orchestrator", async () => {
    for (const runner of ["github-hosted", "self-hosted"]) {
      const claims = claimsFor("artifact-writer", {
        workflow_ref: protocol.workflows.multiarch, runner_environment: runner,
      });
      assert.equal((await request("artifact-writer", claims)).status, 200);
    }
  });
  it("grants the protected follow-up publisher only channel and download scopes", async () => {
    const publisher = {
      workflow_ref: protocol.workflows.multiarchPublish,
      job_workflow_ref: protocol.workflows.multiarchPublish,
      event_name: "workflow_run",
    };
    const channel = await request("channel-writer", claimsFor("channel-writer", publisher));
    assert.equal(channel.status, 200);
    const channelSession = decodeSession((await channel.json()).session_token);
    assert.ok(channelSession.paths.objectPaths.includes("v1/releases/devel.multiarch.json"));
    assert.equal((await request("download-writer", claimsFor("download-writer", publisher))).status, 200);
    assert.equal((await request("artifact-writer", claimsFor("artifact-writer", publisher))).status, 403);
    assert.equal((await request("channel-writer", claimsFor("channel-writer", {
      ...publisher, event_name: "workflow_dispatch",
    }))).status, 403);
  });
  it("grants the architecture-qualified publisher only its three required roles", async () => {
    const publisher = {
      workflow_ref: protocol.workflows.multiarch,
      job_workflow_ref: protocol.workflows.qualifiedPublish,
      event_name: "workflow_dispatch",
    };
    for (const role of ["coordinator", "channel-writer", "download-writer"]) {
      assert.equal((await request(role, claimsFor(role, publisher))).status, 200);
    }
    assert.equal((await request("artifact-writer", claimsFor("artifact-writer", publisher))).status, 403);
    assert.equal((await request("channel-writer", claimsFor("channel-writer", {
      ...publisher, job_workflow_sha: "c".repeat(40),
    }))).status, 403);
  });
});

describe("configuration and protocol", () => {
  it("exposes health only for a complete deployment", async () => {
    const broker = harness();
    const healthy = await broker.fetch(
      new Request(`https://broker.example/healthz?deployment_id=${DEPLOYMENT}`),
      env,
    );
    assert.equal(healthy.status, 200);
    assert.deepEqual(await healthy.json(), {
      status: "ok",
      deployment_id: DEPLOYMENT,
    });

    const incomplete = await broker.fetch(
      new Request("https://broker.example/healthz"),
      { ...env, R2_BUCKET: "" },
    );
    assert.equal(incomplete.status, 503);
    const noDownloads = await broker.fetch(
      new Request("https://broker.example/healthz"),
      { ...env, R2_DOWNLOAD_BUCKET: "" },
    );
    assert.equal(noDownloads.status, 503);
  });

  it("keeps the checked-in protocol synchronized", () => {
    assert.equal(contract.prefix, protocol.r2Prefix);
    assert.deepEqual(contract.roles, Object.keys(protocol.roles).sort());
    assert.equal(contract.request_schema, protocol.requestSchema);
    assert.equal(contract.response_schema, protocol.responseSchema);
  });
});

describe("dual-architecture pin identity", () => {
  it("allows the protected native ARM target to mirror immutable pin inputs", async () => {
    const response = await request("pin-writer", claimsFor("pin-writer", {
      workflow_ref: protocol.workflows.pin,
      job_workflow_ref: protocol.workflows.pinTarget,
      runner_environment: "github-hosted",
      event_name: "schedule",
    }));
    assert.equal(response.status, 200);
  });

  it("rejects an untrusted nested pin workflow", async () => {
    const response = await request("pin-writer", claimsFor("pin-writer", {
      workflow_ref: protocol.workflows.pin,
      job_workflow_ref: protocol.workflows.runnerBuild,
      runner_environment: "github-hosted",
      event_name: "schedule",
    }));
    assert.equal(response.status, 403);
  });
});

describe("least-privilege role policies", () => {
  const cases = [
    [
      "coordinator",
      BUCKET,
      2700,
      ["v1/state/generations/"],
      ["v1/state/development-cycle.json"],
      ["GetObject", "HeadObject", "PutObject"],
    ],
    [
      "artifact-writer",
      BUCKET,
      86400,
      ["v1/inputs/sha256/", "v1/artifacts/"],
      [],
      ["CopyObject", "GetObject", "HeadObject", "ListObjectsV2", "PutObject"],
    ],
    [
      "pin-writer",
      BUCKET,
      20700,
      ["v1/inputs/sha256/"],
      [],
      ["GetObject", "HeadObject", "PutObject"],
    ],
    [
      "channel-writer",
      BUCKET,
      4500,
      [],
      [
        "v1/repos.manifest.json",
        "v1/repos.amd64.manifest.json",
        "v1/repos.aarch64.manifest.json",
        "v1/releases/stable.json",
        "v1/releases/devel.json",
        "v1/releases/stable.amd64.json",
        "v1/releases/devel.amd64.json",
        "v1/releases/stable.arm64.json",
        "v1/releases/devel.arm64.json",
        "v1/releases/devel.multiarch.json",
        "v1/releases/devel.notes.json",
      ],
      ["GetObject", "HeadObject", "PutObject"],
    ],
    [
      "download-writer",
      DOWNLOAD_BUCKET,
      4500,
      ["v1/releases/"],
      [],
      ["GetObject", "HeadObject", "PutObject"],
    ],
    [
      "retention-build-reader",
      BUCKET,
      1800,
      ["v1/artifacts/", "v1/inputs/sha256/", "v1/smoke/broker/"],
      [
        "v1/repos.manifest.json",
        "v1/repos.amd64.manifest.json",
        "v1/repos.aarch64.manifest.json",
        "v1/releases/stable.json",
        "v1/releases/devel.json",
        "v1/releases/stable.amd64.json",
        "v1/releases/devel.amd64.json",
        "v1/releases/stable.arm64.json",
        "v1/releases/devel.arm64.json",
        "v1/releases/devel.multiarch.json",
        "v1/state/retention.json",
        "v1/state/development-cycle.json",
      ],
      ["GetObject", "HeadObject", "ListObjectsV2"],
    ],
    [
      "retention-download-reader",
      DOWNLOAD_BUCKET,
      1800,
      ["v1/releases/", "v1/smoke/broker/"],
      [],
      ["GetObject", "HeadObject", "ListObjectsV2"],
    ],
    [
      "retention-build-deleter",
      BUCKET,
      900,
      ["v1/artifacts/", "v1/inputs/sha256/", "v1/smoke/broker/"],
      [],
      ["DeleteObjects"],
    ],
    [
      "retention-download-deleter",
      DOWNLOAD_BUCKET,
      900,
      ["v1/releases/devel/", "v1/smoke/broker/"],
      [],
      ["DeleteObjects"],
    ],
    [
      "retention-state-writer",
      BUCKET,
      900,
      [],
      ["v1/state/retention.json"],
      ["GetObject", "HeadObject", "PutObject"],
    ],
    [
      "broker-smoke",
      BUCKET,
      900,
      [],
      [`v1/smoke/broker/${"a".repeat(40)}.json`],
      ["HeadObject", "PutObject"],
    ],
    [
      "download-smoke",
      DOWNLOAD_BUCKET,
      900,
      [],
      [`v1/smoke/broker/${"a".repeat(40)}.json`],
      ["HeadObject", "PutObject"],
    ],
  ];

  for (const [role, bucket, ttl, prefixes, objects, actions] of cases) {
    it(`issues only the ${role} scope`, async () => {
      const response = await request(role);
      assert.equal(response.status, 200);
      const body = await response.json();
      assert.equal(body.schema_version, protocol.responseSchema);
      assert.equal(body.prefix, "v1");
      assert.equal(body.bucket, bucket);
      assert.equal(body.endpoint, ENDPOINT);
      const session = decodeSession(body.session_token);
      assert.deepEqual(session.paths.prefixPaths, prefixes);
      assert.deepEqual(session.paths.objectPaths, objects);
      assert.equal(session.exp - session.iat, ttl);
      assert.deepEqual(session.actions, actions);
      assert.ok(!session.actions.some((action) => /Multipart/u.test(action)));
      assert.ok(
        !(
          session.actions.some((action) => /^DeleteObjects?$/u.test(action)) &&
          session.actions.includes("PutObject")
        ),
      );
    });
  }
});

describe("retention workflow identity", () => {
  for (const role of [
    "retention-build-reader",
    "retention-build-deleter",
    "retention-download-reader",
    "retention-download-deleter",
    "retention-state-writer",
  ]) {
    it(`allows scheduled ${role} access only from protected main`, async () => {
      const response = await request(role);
      assert.equal(response.status, 200);
      for (const overrides of [
        { event_name: "push" },
        { workflow_ref: protocol.workflows.system },
        { ref: "refs/heads/feature" },
        { ref_protected: "false" },
        { environment: "build" },
        { runner_environment: "self-hosted" },
      ]) {
        const rejected = await request(
          role,
          claimsFor(role, overrides),
        );
        assert.equal(rejected.status, 403);
        assert.deepEqual(await rejected.json(), { error: "access_denied" });
      }
    });
  }
});

describe("automatic package-chain identity", () => {
  const packageEntry = {
    workflow_ref: protocol.workflows.packages,
    job_workflow_ref: protocol.workflows.packages,
    event_name: "workflow_run",
  };

  for (const role of ["coordinator", "channel-writer"]) {
    it(`allows ${role} only for the direct package workflow_run`, async () => {
      const response = await request(role, claimsFor(role, packageEntry));
      assert.equal(response.status, 200);
    });
  }

  it("rejects downloads-bucket access from the package workflow", async () => {
    const response = await request(
      "download-writer",
      claimsFor("download-writer", packageEntry),
    );
    assert.equal(response.status, 403);
  });

  it("allows the package workflow_run to call the reusable artifact writer", async () => {
    const response = await request(
      "artifact-writer",
      claimsFor("artifact-writer", {
        workflow_ref: protocol.workflows.packages,
        event_name: "workflow_run",
      }),
    );
    assert.equal(response.status, 200);
  });

  for (const role of ["coordinator", "artifact-writer", "channel-writer"]) {
    it(`rejects ${role} workflow_run access from the System workflow`, async () => {
      const response = await request(
        role,
        claimsFor(role, {
          workflow_ref: protocol.workflows.system,
          job_workflow_ref:
            role === "artifact-writer"
              ? protocol.workflows.runnerBuild
              : protocol.workflows.system,
          event_name: "workflow_run",
        }),
      );
      assert.equal(response.status, 403);
      assert.deepEqual(await response.json(), { error: "access_denied" });
    });
  }
});

describe("build runner routing", () => {
  for (const runnerEnvironment of ["github-hosted", "self-hosted"]) {
    it(`allows the reusable artifact writer on ${runnerEnvironment}`, async () => {
      const response = await request(
        "artifact-writer",
        claimsFor("artifact-writer", { runner_environment: runnerEnvironment }),
      );
      assert.equal(response.status, 200);
    });
  }
});

describe("manual ARM64 experimental release identity", () => {
  const arm64 = {
    workflow_ref: protocol.workflows.arm64Experimental,
    event_name: "workflow_dispatch",
  };

  for (const jobWorkflow of [
    protocol.workflows.system,
    protocol.workflows.packages,
    protocol.workflows.release,
  ]) {
    for (const role of ["coordinator", "channel-writer"]) {
      it(`allows ${role} through ${jobWorkflow}`, async () => {
        const response = await request(role, claimsFor(role, {
          ...arm64,
          job_workflow_ref: jobWorkflow,
        }));
        assert.equal(response.status, 200);
      });
    }
  }

  it("allows the ARM64 chain to call the reusable artifact writer", async () => {
    const response = await request("artifact-writer", claimsFor("artifact-writer", {
      ...arm64,
      job_workflow_ref: protocol.workflows.runnerBuild,
    }));
    assert.equal(response.status, 200);
  });

  it("allows only the reusable Release stage to write downloads", async () => {
    const allowed = await request("download-writer", claimsFor("download-writer", {
      ...arm64,
      job_workflow_ref: protocol.workflows.release,
    }));
    assert.equal(allowed.status, 200);
    const rejected = await request("download-writer", claimsFor("download-writer", {
      ...arm64,
      job_workflow_ref: protocol.workflows.system,
    }));
    assert.equal(rejected.status, 403);
  });

  it("rejects indirect ARM64 access outside a manual protected-main run", async () => {
    for (const overrides of [
      { event_name: "push" },
      { ref: "refs/heads/feature" },
      { ref_protected: "false" },
      { job_workflow_ref: protocol.workflows.stable },
    ]) {
      const response = await request("coordinator", claimsFor("coordinator", {
        ...arm64,
        job_workflow_ref: protocol.workflows.system,
        ...overrides,
      }));
      assert.equal(response.status, 403);
    }
  });
});

describe("automatic release ISO identity", () => {
  const releaseWorkflowRun = {
    workflow_ref: protocol.workflows.release,
    event_name: "workflow_run",
  };

  it("allows Release workflow_run to call the reusable artifact writer", async () => {
    const response = await request(
      "artifact-writer",
      claimsFor("artifact-writer", releaseWorkflowRun),
    );
    assert.equal(response.status, 200);
  });

  it("allows a direct automatic Release job to publish the channel document", async () => {
    const response = await request(
      "channel-writer",
      claimsFor("channel-writer", {
        ...releaseWorkflowRun,
        job_workflow_ref: protocol.workflows.release,
      }),
    );
    assert.equal(response.status, 200);
  });

  it("allows a direct automatic Release job to reserve its generation", async () => {
    const response = await request(
      "coordinator",
      claimsFor("coordinator", {
        ...releaseWorkflowRun,
        job_workflow_ref: protocol.workflows.release,
      }),
    );
    assert.equal(response.status, 200);
    const body = await response.json();
    const session = decodeSession(body.session_token);
    assert.deepEqual(session.paths.prefixPaths, ["v1/state/generations/"]);
    assert.deepEqual(session.paths.objectPaths, ["v1/state/development-cycle.json"]);
  });

  it("keeps automatic Release coordinator access direct and event-specific", async () => {
    const base = {
      ...releaseWorkflowRun,
      job_workflow_ref: protocol.workflows.release,
    };
    const rejected = [
      { event_name: "push" },
      { job_workflow_ref: protocol.workflows.runnerBuild },
      { workflow_ref: protocol.workflows.system },
      { ref: "refs/heads/feature" },
      { ref_protected: "false" },
      { environment: "channel-publisher" },
      { runner_environment: "self-hosted" },
    ];
    for (const overrides of rejected) {
      const response = await request(
        "coordinator",
        claimsFor("coordinator", { ...base, ...overrides }),
      );
      assert.equal(response.status, 403);
      assert.deepEqual(await response.json(), { error: "access_denied" });
    }
  });

  it("keeps automatic Release workflow roles synchronized with broker policy", async () => {
    for (const role of [
      "coordinator",
      "channel-writer",
      "download-writer",
    ]) {
      assert.match(releaseWorkflow, new RegExp(`--role ${role}\\b`, "u"));
    }
    const directRoles = [
      ["coordinator", "build-coordinator"],
      ["channel-writer", "channel-publisher"],
      ["download-writer", "channel-publisher"],
    ];
    for (const [role, environment] of directRoles) {
      const response = await request(
        role,
        claimsFor(role, {
          ...releaseWorkflowRun,
          environment,
          job_workflow_ref: protocol.workflows.release,
        }),
      );
      assert.equal(response.status, 200);
    }
  });

  it("rejects artifact access from a direct automatic Release job", async () => {
    const response = await request(
      "artifact-writer",
      claimsFor("artifact-writer", {
        ...releaseWorkflowRun,
        job_workflow_ref: protocol.workflows.release,
      }),
    );
    assert.equal(response.status, 403);
    assert.deepEqual(await response.json(), { error: "access_denied" });
  });
});

describe("stable patch workflow identity", () => {
  for (const role of ["coordinator", "channel-writer", "download-writer"]) {
    it(`allows ${role} for a direct stable workflow dispatch`, async () => {
      const response = await request(
        role,
        claimsFor(role, {
          workflow_ref: protocol.workflows.stable,
          job_workflow_ref: protocol.workflows.stable,
          event_name: "workflow_dispatch",
        }),
      );
      assert.equal(response.status, 200);
    });
  }

  it("allows stable to call the reusable artifact writer", async () => {
    const response = await request(
      "artifact-writer",
      claimsFor("artifact-writer", {
        workflow_ref: protocol.workflows.stable,
        event_name: "workflow_dispatch",
      }),
    );
    assert.equal(response.status, 200);
  });
});

describe("stable release through its reusable workflows", () => {
  const stable = (role, jobWorkflow, overrides = {}) => claimsFor(role, {
    workflow_ref: protocol.workflows.stable,
    job_workflow_ref: jobWorkflow,
    event_name: "workflow_dispatch",
    ...overrides,
  });

  it("lets the component farm and Release reserve generations for a Stable dispatch", async () => {
    for (const workflow of [protocol.workflows.componentFarm, protocol.workflows.release]) {
      assert.equal((await request("coordinator", stable("coordinator", workflow))).status, 200);
    }
  });

  it("lets Release publish the Stable images and release documents", async () => {
    for (const role of ["channel-writer", "download-writer"]) {
      assert.equal((await request(role, stable(role, protocol.workflows.release))).status, 200);
    }
  });

  it("gives the component farm no channel or download access", async () => {
    for (const role of ["channel-writer", "download-writer"]) {
      assert.equal((await request(role, stable(role, protocol.workflows.componentFarm))).status, 403);
    }
  });

  it("reaches nothing else through a Stable dispatch", async () => {
    for (const workflow of [protocol.workflows.system, protocol.workflows.packages, protocol.workflows.runnerBuild]) {
      assert.equal((await request("coordinator", stable("coordinator", workflow))).status, 403);
      assert.equal((await request("channel-writer", stable("channel-writer", workflow))).status, 403);
      assert.equal((await request("download-writer", stable("download-writer", workflow))).status, 403);
    }
    assert.equal((await request("mirror-writer", stable("mirror-writer", protocol.workflows.release))).status, 403);
    assert.equal((await request("pin-writer", stable("pin-writer", protocol.workflows.release))).status, 403);
  });

  it("requires a manual dispatch of the exact workflow revision", async () => {
    for (const role of ["coordinator", "channel-writer", "download-writer"]) {
      const claims = stable(role, protocol.workflows.release);
      for (const event_name of ["schedule", "workflow_run", "pull_request", "push"]) {
        assert.equal((await request(role, { ...claims, event_name })).status, 403, `${role} ${event_name}`);
      }
      assert.equal((await request(role, { ...claims, job_workflow_sha: "c".repeat(40) })).status, 403);
      assert.equal((await request(role, { ...claims, ref: "refs/heads/other" })).status, 403);
    }
  });

  it("does not extend Stable's nested access to the Development orchestrator", async () => {
    for (const role of ["channel-writer", "download-writer"]) {
      assert.equal((await request(role, claimsFor(role, {
        workflow_ref: protocol.workflows.multiarch, job_workflow_ref: protocol.workflows.release,
        event_name: "workflow_dispatch",
      }))).status, 403);
    }
  });
});

describe("identity boundaries", () => {
  const rejected = [
    ["wrong repository id", { repository_id: "9" }],
    ["unprotected ref", { ref_protected: "false" }],
    ["wrong branch", { ref: "refs/heads/feature" }],
    ["wrong environment", { environment: "production" }],
    ["wrong runner", { runner_environment: "self-hosted" }],
    ["wrong workflow", { workflow_ref: protocol.workflows.broker }],
  ];

  for (const [name, overrides] of rejected) {
    it(`rejects ${name}`, async () => {
      const response = await request(
        "coordinator",
        claimsFor("coordinator", overrides),
      );
      assert.equal(response.status, 403);
      assert.deepEqual(await response.json(), { error: "access_denied" });
    });
  }

  it("rejects an unknown signing key", async () => {
    const response = await request("coordinator", claimsFor("coordinator"), {
      kid: "unknown",
    });
    assert.equal(response.status, 401);
  });

  it("rejects an invalid signature", async () => {
    const other = await crypto.subtle.generateKey(
      {
        name: "RSASSA-PKCS1-v1_5",
        modulusLength: 2048,
        publicExponent: new Uint8Array([1, 0, 1]),
        hash: "SHA-256",
      },
      true,
      ["sign", "verify"],
    );
    const response = await request("coordinator", claimsFor("coordinator"), {
      key: other.privateKey,
    });
    assert.equal(response.status, 401);
  });
});

describe("2.0 publisher identity", () => {
  const PKG2_BUCKET = "freesense-pkg2";
  const v2Env = Object.freeze({ ...env, R2_PKG2_BUCKET: PKG2_BUCKET });
  const v2Roles = ["v2-package-writer", "v2-optional-writer", "v2-system-writer", "v2-promote-writer", "v2-download-writer", "v2-mirror-writer", "v2-farm-stager"];
  const v2Workflow = (role) => role === "v2-optional-writer"
    ? protocol.workflows.v2PublishOptional
    : role === "v2-system-writer"
      ? protocol.workflows.v2PublishSystem
      : role === "v2-promote-writer"
        ? protocol.workflows.v2Promote
        : role === "v2-mirror-writer" || role === "v2-farm-stager"
          ? protocol.workflows.v2Pin
          : protocol.workflows.v2Publish;
  const v1Roles = Object.keys(protocol.roles).filter((role) => !v2Roles.includes(role));
  const V2_REF = "refs/heads/2.0";

  const v2Claims = (overrides = {}) => claimsFor("coordinator", {
    ref: V2_REF,
    environment: "publish-2.0",
    event_name: "workflow_dispatch",
    workflow_ref: protocol.workflows.v2Build,
    job_workflow_ref: protocol.workflows.v2Publish,
    job_workflow_sha: "b".repeat(40),
    ...overrides,
  });
  // The Optional role only accepts its own reusable workflow; the others only the system one.
  // The promote workflow is dispatched by hand: it is its own caller, not called by the build.
  const v2For = (role, overrides = {}) => v2Claims({
    ...(role === "v2-promote-writer" ? { workflow_ref: protocol.workflows.v2Promote } : {}),
    ...(role === "v2-mirror-writer" ? { workflow_ref: protocol.workflows.v2Pin } : {}),
    job_workflow_ref: v2Workflow(role),
    ...overrides,
  });
  const onMain = (workflow) => workflow.replace("@refs/heads/2.0", "@refs/heads/main");
  const on20 = (workflow) => workflow.replace("@refs/heads/main", "@refs/heads/2.0");

  async function denied(role, claims, label) {
    const response = await request(role, claims, undefined, v2Env);
    assert.equal(response.status, 403, `${role}: ${label}`);
    assert.deepEqual(await response.json(), { error: "access_denied" });
  }

  it("pins the two workflow identities to the 2.0 branch", () => {
    const base = `${protocol.githubRepository}/.github/workflows`;
    assert.equal(protocol.workflows.v2Build, `${base}/v2-build.yml@refs/heads/2.0`);
    assert.equal(protocol.workflows.v2Publish, `${base}/v2-publish.yml@refs/heads/2.0`);
    assert.equal(protocol.workflows.v2PublishOptional,
      `${base}/v2-publish-optional.yml@refs/heads/2.0`);
    assert.equal(protocol.workflows.v2PublishSystem,
      `${base}/v2-publish-system.yml@refs/heads/2.0`);
    assert.equal(protocol.workflows.v2Promote, `${base}/v2-promote.yml@refs/heads/2.0`);
  });

  it("issues the v2-mirror-writer scope only below pin/freebsd-16-amd64/ and only to v2-pin.yml", async () => {
    const root = "pin/freebsd-16-amd64";
    assert.equal(protocol.workflows.v2Pin, `${protocol.githubRepository}/.github/workflows/v2-pin.yml@refs/heads/2.0`);
    const response = await request("v2-mirror-writer", v2For("v2-mirror-writer"), undefined, v2Env);
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.equal(body.bucket, PKG2_BUCKET);
    assert.equal(body.prefix, "pin");
    assert.equal(contract.role_prefixes["v2-mirror-writer"], "pin");
    const session = decodeSession(body.session_token);
    assert.deepEqual(session.paths, {
      prefixPaths: [`${root}/sets/`, `${root}/builder-image/`, `${root}/staging/`],
      objectPaths: [`${root}/current.json`, `${root}/index.json`],
    });
    assert.deepEqual(session.actions, ["GetObject", "HeadObject", "ListObjectsV2", "PutObject", "DeleteObjects"]);
    assert.equal(session.exp - session.iat, 1800);
    // No other 2.0 role is deletable, and this role cannot be used from another workflow, branch, event or environment.
    for (const role of v2Roles.filter((name) => name !== "v2-mirror-writer")) {
      assert.ok(!protocol.roles[role].actions.includes("DeleteObjects"), role);
      await denied(role, v2For("v2-mirror-writer"), "the pin workflow");
    }
    for (const [label, claims] of [
      ["the build workflow", v2Claims()],
      ["another job workflow", v2For("v2-mirror-writer", { job_workflow_ref: protocol.workflows.v2Publish })],
      ["main", v2For("v2-mirror-writer", { workflow_ref: onMain(protocol.workflows.v2Pin),
        job_workflow_ref: onMain(protocol.workflows.v2Pin), ref: "refs/heads/main" })],
      ["a schedule event", v2For("v2-mirror-writer", { event_name: "schedule" })],
      ["another environment", v2For("v2-mirror-writer", { environment: "build" })],
    ]) {
      await denied("v2-mirror-writer", claims, label);
    }
  });

  for (const [role, bucket, prefixes, objects] of [
    ["v2-package-writer", PKG2_BUCKET, ["v2/repositories/"], ["v2/channels/devel.json"]],
    ["v2-optional-writer", PKG2_BUCKET, ["v2/optional/"], []],
    ["v2-system-writer", PKG2_BUCKET, ["v2/base/", "v2/system/", "v2/releases/"], [
      "v2/channels/test.json", "v2/channels/test.json.sig", "v2/trust/root.json", "v2/trust/root.json.sig"]],
    ["v2-promote-writer", PKG2_BUCKET, [], ["v2/channels/devel.json", "v2/channels/devel.json.sig"]],
    ["v2-download-writer", DOWNLOAD_BUCKET, ["v2/releases/devel/"], []],
  ]) {
    it(`issues only the ${role} scope`, async () => {
      const response = await request(role, v2For(role), undefined, v2Env);
      assert.equal(response.status, 200);
      const body = await response.json();
      assert.deepEqual(Object.keys(body).sort(), contract.response_fields);
      assert.equal(body.bucket, bucket);
      assert.equal(body.prefix, contract.role_prefixes[role]);
      const session = decodeSession(body.session_token);
      assert.equal(session.bucket, bucket);
      assert.deepEqual(session.paths, { prefixPaths: prefixes, objectPaths: objects });
      assert.deepEqual(session.actions, ["GetObject", "HeadObject", "PutObject"]);
      assert.equal(session.exp - session.iat, 1800);
    });
  }

  it("binds each 2.0 role to its own reusable workflow", async () => {
    const response = await request("v2-optional-writer", v2For("v2-optional-writer"),
      undefined, v2Env);
    assert.equal(response.status, 200);
    await denied("v2-optional-writer", v2Claims(), "the system publish workflow");
    for (const role of ["v2-package-writer", "v2-download-writer", "v2-system-writer"]) {
      await denied(role, v2Claims({
        job_workflow_ref: protocol.workflows.v2PublishOptional,
      }), "the Optional publish workflow");
    }
    // The System role accepts its own workflow only; no other role accepts it.
    assert.equal((await request("v2-system-writer", v2For("v2-system-writer"), undefined, v2Env)).status, 200);
    await denied("v2-system-writer", v2Claims(), "the image publish workflow");
    for (const role of ["v2-package-writer", "v2-optional-writer", "v2-download-writer", "v2-promote-writer"]) {
      await denied(role, v2Claims({ job_workflow_ref: protocol.workflows.v2PublishSystem }),
        "the System publish workflow");
    }
    // The promote role accepts a hand dispatch of v2-promote.yml only: not a build call, not another role's file.
    assert.equal((await request("v2-promote-writer", v2For("v2-promote-writer"), undefined, v2Env)).status, 200);
    await denied("v2-promote-writer", v2Claims({ job_workflow_ref: protocol.workflows.v2PublishSystem }),
      "the System publish workflow");
    await denied("v2-promote-writer", v2Claims(), "the image publish workflow");
    for (const role of ["v2-package-writer", "v2-optional-writer", "v2-system-writer", "v2-download-writer"]) {
      await denied(role, v2For("v2-promote-writer"), "the promote workflow");
    }
    await denied("v2-promote-writer", v2For("v2-promote-writer", {
      job_workflow_ref: onMain(protocol.workflows.v2Promote),
      workflow_ref: onMain(protocol.workflows.v2Promote),
    }), "promote file from main");
    await denied("v2-promote-writer", v2For("v2-promote-writer", {
      job_workflow_sha: "c".repeat(40),
    }), "other revision of the promote file");
    await denied("v2-promote-writer", v2For("v2-promote-writer", {
      workflow_ref: protocol.workflows.v2Build,
    }), "promote file called by the build");
    await denied("v2-promote-writer", v2For("v2-promote-writer", { event_name: "schedule" }), "scheduled promotion");
    await denied("v2-promote-writer", v2For("v2-promote-writer", { environment: "build" }), "wrong environment");
    await denied("v2-system-writer", v2For("v2-system-writer", {
      job_workflow_ref: onMain(protocol.workflows.v2PublishSystem),
    }), "System publish file from main");
    await denied("v2-system-writer", v2For("v2-system-writer", {
      job_workflow_sha: "c".repeat(40),
    }), "other revision of the System publish file");
    await denied("v2-optional-writer", v2For("v2-optional-writer", {
      job_workflow_ref: onMain(protocol.workflows.v2PublishOptional),
    }), "Optional publish file from main");
    await denied("v2-optional-writer", v2For("v2-optional-writer", {
      workflow_ref: protocol.workflows.v2PublishOptional,
    }), "Optional publish file dispatched directly");
    await denied("v2-optional-writer", v2For("v2-optional-writer", {
      job_workflow_sha: "c".repeat(40),
    }), "other revision of the Optional publish file");
    await denied("v2-optional-writer", v2For("v2-optional-writer", {
      environment: "build",
    }), "wrong environment");
  });

  it("keeps the devel channel to the promote role and the test channel and trust root to the release role", async () => {
    const claims = (role) => v2For(role);
    const system = protocol.roles["v2-system-writer"];
    assert.deepEqual(system.prefixPaths(claims("v2-system-writer")), ["v2/base/", "v2/system/", "v2/releases/"]);
    assert.deepEqual(system.objectPaths(claims("v2-system-writer")), [
      "v2/channels/test.json", "v2/channels/test.json.sig", "v2/trust/root.json", "v2/trust/root.json.sig"]);
    assert.equal(system.prefixPaths(claims("v2-system-writer")).some((path) => "v2/channels/".startsWith(path)), false);
    const promote = protocol.roles["v2-promote-writer"];
    assert.equal(promote.bucket, "packages2");
    assert.deepEqual(promote.actions, ["GetObject", "HeadObject", "PutObject"]);
    assert.deepEqual(promote.paths(claims("v2-promote-writer")), ["v2/channels/devel.json", "v2/channels/devel.json.sig"]);
    assert.equal(promote.prefixPaths, undefined);
    assert.equal(promote.pathKind, "object");
    assert.equal(promote.ttlSeconds, 1800);
    for (const forbidden of ["ListObjectsV2", "DeleteObjects", "DeleteObject", "CopyObject",
      "CreateMultipartUpload", "UploadPart", "CompleteMultipartUpload"]) {
      assert.ok(!promote.actions.includes(forbidden), forbidden);
      assert.ok(!system.actions.includes(forbidden), forbidden);
    }
    // No other 2.0 role can write the devel channel, except the unused package role of the image publisher file.
    for (const role of ["v2-optional-writer", "v2-system-writer", "v2-download-writer"]) {
      const definition = protocol.roles[role];
      const objects = [...(definition.objectPaths?.(claims(role)) ?? []), ...(definition.paths?.(claims(role)) ?? [])];
      assert.ok(!objects.some((path) => path.startsWith("v2/channels/devel")), role);
    }
    const body = await (await request("v2-promote-writer", claims("v2-promote-writer"), undefined, v2Env)).json();
    const session = decodeSession(body.session_token);
    assert.deepEqual(session.paths, { prefixPaths: [], objectPaths: ["v2/channels/devel.json", "v2/channels/devel.json.sig"] });
  });

  it("limits the Optional role to Get/Head/Put under v2/optional/ in pkg2", async () => {
    const definition = protocol.roles["v2-optional-writer"];
    assert.equal(definition.bucket, "packages2");
    assert.deepEqual(definition.actions, ["GetObject", "HeadObject", "PutObject"]);
    for (const forbidden of ["ListObjectsV2", "DeleteObjects", "DeleteObject", "CopyObject",
      "CreateMultipartUpload", "UploadPart", "CompleteMultipartUpload"]) {
      assert.ok(!definition.actions.includes(forbidden), forbidden);
    }
    const claims = v2For("v2-optional-writer");
    assert.deepEqual(definition.paths(claims), ["v2/optional/"]);
    assert.equal(definition.objectPaths, undefined);
    assert.equal(definition.ttlSeconds, 1800);
    const body = await (await request("v2-optional-writer", claims, undefined, v2Env)).json();
    const session = decodeSession(body.session_token);
    assert.equal(session.bucket, PKG2_BUCKET);
    assert.deepEqual(session.paths.prefixPaths, ["v2/optional/"]);
  });

  it("refuses every other identity", async () => {
    const cases = [
      ["main ref", { ref: "refs/heads/main" }],
      ["other branch", { ref: "refs/heads/2.0-test" }],
      ["tag named 2.0", { ref: "refs/tags/2.0", ref_type: "tag" }],
      ["tag ref type", { ref_type: "tag" }],
      ["unprotected ref", { ref_protected: "false" }],
      ["self-hosted runner", { runner_environment: "self-hosted" }],
      ["signing environment", { environment: "signing-2.0" }],
      ["1.x publisher environment", { environment: "channel-publisher" }],
      ["build environment", { environment: "build" }],
      ["subject of another environment", {
        sub: `${protocol.githubSubjectPrefix}:environment:channel-publisher`,
      }],
      ["subject of the branch", { sub: `${protocol.githubSubjectPrefix}:ref:${V2_REF}` }],
      ["schedule", { event_name: "schedule" }],
      ["push", { event_name: "push" }],
      ["pull request", { event_name: "pull_request" }],
      ["workflow_run", { event_name: "workflow_run" }],
      ["a job of the build workflow itself", {
        job_workflow_ref: protocol.workflows.v2Build,
      }],
      ["no job workflow claim", {
        job_workflow_ref: undefined,
        job_workflow_sha: undefined,
      }],
      ["publish file from main", {
        job_workflow_ref: onMain(protocol.workflows.v2Publish),
      }],
      ["other revision of the publish file", { job_workflow_sha: "c".repeat(40) }],
      ["the dispatch stub on main", {
        workflow_ref: onMain(protocol.workflows.v2Build),
      }],
      ["publish file dispatched directly", {
        workflow_ref: protocol.workflows.v2Publish,
      }],
      ["another 2.0 workflow as caller", {
        workflow_ref: on20(protocol.workflows.release),
      }],
      ["another 2.0 reusable workflow", {
        job_workflow_ref: on20(protocol.workflows.runnerBuild),
      }],
      ["other repository", { repository: "FreeSense-org/freesense" }],
      ["other repository id", { repository_id: "9" }],
      ["other owner id", { repository_owner_id: "9" }],
      ["private repository", { repository_visibility: "private" }],
    ];
    for (const role of v2Roles) {
      for (const [label, overrides] of cases) {
        // A direct dispatch carries no job workflow claim of its own, as for every direct 1.x workflow.
        const direct = ["v2-promote-writer", "v2-mirror-writer", "v2-farm-stager"].includes(role);
        if (direct && label === "no job workflow claim") continue;
        // The promote file is its own caller, so "dispatched directly" is its normal form.
        if (direct && ["publish file dispatched directly"].includes(label)) continue;
        await denied(role, v2For(role, overrides), label);
      }
    }
  });

  it("keeps the 2.0 roles unreachable from main", async () => {
    for (const role of v2Roles) {
      await denied(role, v2Claims({
        ref: "refs/heads/main",
        workflow_ref: onMain(protocol.workflows.v2Build),
        job_workflow_ref: onMain(v2Workflow(role)),
      }), "2.0 files run on main");
      for (const v1Role of v1Roles) {
        await denied(role, claimsFor(v1Role), `identity of ${v1Role}`);
        await denied(role, claimsFor(v1Role, { environment: "publish-2.0" }),
          `identity of ${v1Role} in publish-2.0`);
      }
    }
  });

  it("keeps every 1.x role unreachable from refs/heads/2.0", async () => {
    assert.equal(v1Roles.length, 14);
    for (const role of v1Roles) {
      const original = claimsFor(role);
      // The identity accepted on main, moved to the 2.0 branch: the ref alone,
      // then with its workflow files taken from that branch too.
      await denied(role, { ...original, ref: V2_REF }, "ref only");
      await denied(role, {
        ...original,
        ref: V2_REF,
        workflow_ref: on20(original.workflow_ref),
        job_workflow_ref: on20(original.job_workflow_ref),
      }, "workflows from 2.0");
      await denied(role, v2Claims(), "the 2.0 publisher");
      await denied(role, v2For("v2-optional-writer"), "the 2.0 Optional publisher");
      await denied(role, v2Claims({ environment: original.environment }),
        "the 2.0 publisher in the role's environment");
    }
  });

  it("leaves the 1.x role definitions bound to main and v1", () => {
    for (const role of v1Roles) {
      const definition = protocol.roles[role];
      assert.equal(definition.ref, undefined, role);
      assert.equal(definition.prefix, undefined, role);
      assert.ok(!definition.environments.includes("publish-2.0"), role);
      assert.notEqual(definition.bucket, "packages2", role);
      const claims = claimsFor(role);
      for (const kind of ["paths", "prefixPaths", "objectPaths"]) {
        for (const path of definition[kind]?.(claims) ?? []) {
          assert.ok(path.startsWith("v1/"), `${role} ${path}`);
        }
      }
    }
  });

  it("issues identical 1.x credentials whatever R2_PKG2_BUCKET holds", async () => {
    const values = [undefined, "", "  ", "x", "bad/name", 7, BUCKET, DOWNLOAD_BUCKET,
      PKG2_BUCKET];
    for (const role of v1Roles) {
      const expected = await (await request(role)).json();
      assert.equal(expected.prefix, "v1", role);
      for (const value of values) {
        const response = await request(role, claimsFor(role), undefined, {
          ...env, R2_PKG2_BUCKET: value,
        });
        assert.equal(response.status, 200, `${role} ${value}`);
        assert.deepEqual(await response.json(), expected);
      }
    }
  });

  it("disables only the 2.0 package role without a usable bucket", async () => {
    for (const value of [undefined, "", "bad/name", 7, BUCKET, DOWNLOAD_BUCKET]) {
      const environment = { ...env, R2_PKG2_BUCKET: value };
      const packages = await request("v2-package-writer", v2Claims(), undefined, environment);
      assert.equal(packages.status, 503, String(value));
      assert.deepEqual(await packages.json(), { error: "broker_unavailable" });
      const optional = await request("v2-optional-writer", v2For("v2-optional-writer"),
        undefined, environment);
      assert.equal(optional.status, 503, String(value));
      assert.deepEqual(await optional.json(), { error: "broker_unavailable" });
      const downloads = await request("v2-download-writer", v2Claims(), undefined, environment);
      assert.equal(downloads.status, 200, String(value));
      const health = await harness().fetch(
        new Request("https://broker.example/healthz"), environment,
      );
      assert.equal(health.status, 200, String(value));
      // The identity is judged first: a stranger learns nothing about settings.
      const stranger = await request("v2-package-writer",
        v2Claims({ ref: "refs/heads/main" }), undefined, environment);
      assert.equal(stranger.status, 403);
    }
  });

  it("deploys with its own bucket for 2.0 packages", () => {
    const wrangler = JSON.parse(
      readFileSync(new URL("../wrangler.jsonc", import.meta.url), "utf8"),
    );
    assert.equal(wrangler.vars.R2_BUCKET, "freesense-pkg");
    assert.equal(wrangler.vars.R2_DOWNLOAD_BUCKET, "freesense-downloads");
    assert.equal(wrangler.vars.R2_PKG2_BUCKET, "freesense-pkg2");
  });
});

describe("2.0 roles from the builder repository", () => {
  const v2Env = Object.freeze({ ...env, R2_PKG2_BUCKET: "freesense-pkg2" });
  const roles = ["v2-package-writer", "v2-optional-writer", "v2-system-writer", "v2-promote-writer", "v2-download-writer", "v2-mirror-writer"];
  const w = protocol.builderWorkflows;
  const caller = (role) => role === "v2-optional-writer" ? w.publishOptional
    : role === "v2-system-writer" ? w.publishSystem
      : role === "v2-promote-writer" ? w.promote
        : role === "v2-mirror-writer" ? w.pin : w.publish;
  const direct = (role) => role === "v2-promote-writer" || role === "v2-mirror-writer";
  const claimsOf = (role, overrides = {}) => claimsFor("coordinator", {
    repository: protocol.builderRepository,
    repository_id: protocol.builderRepositoryId,
    sub: `${protocol.builderSubjectPrefix}:environment:publish-2.0`,
    ref: "refs/heads/main",
    environment: "publish-2.0",
    event_name: "workflow_dispatch",
    workflow_ref: direct(role) ? caller(role) : w.build,
    job_workflow_ref: caller(role),
    job_workflow_sha: "b".repeat(40),
    ...overrides,
  });
  async function status(role, claims) {
    return (await request(role, claims, undefined, v2Env)).status;
  }

  it("names the repository, its id, subject and main-branch workflows", () => {
    assert.equal(protocol.builderRepository, "FreeSense-org/freesense-builder");
    assert.equal(protocol.builderSubjectPrefix, "repo:FreeSense-org@297040764/freesense-builder@1485009300");
    assert.equal(w.build, "FreeSense-org/freesense-builder/.github/workflows/v2-build.yml@refs/heads/main");
    assert.equal(w.pin, "FreeSense-org/freesense-builder/.github/workflows/v2-pin.yml@refs/heads/main");
  });

  it("issues each v2 role to its workflow in the builder repository with the same scope as before", async () => {
    for (const role of roles) {
      const response = await request(role, claimsOf(role), undefined, v2Env);
      assert.equal(response.status, 200, role);
      const body = await response.json();
      assert.equal(body.prefix, protocol.roles[role].prefix, role);
    }
  });

  it("denies the builder repository every role that is not a v2 role", async () => {
    for (const role of Object.keys(protocol.roles).filter((name) => !roles.includes(name))) {
      assert.equal(await status(role, claimsOf("v2-mirror-writer")), 403, role);
    }
  });

  it("binds the builder repository to its own identity, branch, environment and workflows", async () => {
    for (const role of roles) {
      for (const [label, overrides] of [
        ["the 2.0 branch", { ref: "refs/heads/2.0" }],
        ["another branch", { ref: "refs/heads/feature" }],
        ["an unprotected ref", { ref_protected: "false" }],
        ["a wrong repository id", { repository_id: "1307808114" }],
        ["a subject of the old repository", { sub: `${protocol.githubSubjectPrefix}:environment:publish-2.0` }],
        ["another environment", { environment: "build", sub: `${protocol.builderSubjectPrefix}:environment:build` }],
        ["a private repository", { repository_visibility: "private" }],
        ["an old repository workflow", { workflow_ref: protocol.workflows.v2Build, job_workflow_ref: protocol.workflows.v2Publish }],
        ["a schedule event", { event_name: "schedule" }],
      ]) {
        assert.equal(await status(role, claimsOf(role, overrides)), 403, `${role}: ${label}`);
      }
    }
    assert.equal(await status("v2-optional-writer", claimsOf("v2-optional-writer", { job_workflow_ref: w.publish })), 403);
    assert.equal(await status("v2-mirror-writer", claimsOf("v2-mirror-writer", { workflow_ref: w.build })), 403);
  });

  it("issues v2-farm-stager only to the farm job of v2-pin.yml on the shared runner: add and list below staging/", async () => {
    const stager = (overrides = {}) => claimsOf("v2-mirror-writer", {
      environment: "stage-2.0",
      sub: `${protocol.builderSubjectPrefix}:environment:stage-2.0`,
      runner_environment: "self-hosted",
      ...overrides,
    });
    const response = await request("v2-farm-stager", stager(), undefined, v2Env);
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.equal(body.prefix, "pin");
    assert.equal(contract.role_prefixes["v2-farm-stager"], "pin");
    const session = decodeSession(body.session_token);
    assert.deepEqual(session.paths, { prefixPaths: ["pin/freebsd-16-amd64/staging/"], objectPaths: [] });
    assert.deepEqual(session.actions, ["HeadObject", "ListObjectsV2", "PutObject"]);
    assert.equal(session.exp - session.iat, 1800);
    for (const [label, overrides] of [
      ["a GitHub-hosted runner", { runner_environment: "github-hosted" }],
      ["the publish environment", { environment: "publish-2.0", sub: `${protocol.builderSubjectPrefix}:environment:publish-2.0` }],
      ["the build workflow", { workflow_ref: w.build, job_workflow_ref: w.build }],
      ["another branch", { ref: "refs/heads/feature" }],
      ["a schedule event", { event_name: "schedule" }],
    ]) {
      assert.equal(await status("v2-farm-stager", stager(overrides)), 403, label);
    }
    // Never from the old 2.0 branch of this repository.
    assert.equal(await status("v2-farm-stager", stager({
      repository: protocol.githubRepository, repository_id: protocol.githubRepositoryId,
      sub: `${protocol.githubSubjectPrefix}:environment:stage-2.0`, ref: "refs/heads/2.0",
      workflow_ref: protocol.workflows.v2Pin, job_workflow_ref: protocol.workflows.v2Pin })), 403, "the old 2.0 branch");
    // The stager's identity gets no other role.
    for (const role of roles) {
      assert.equal(await status(role, stager()), 403, role);
    }
  });

  it("keeps the old repository's claims for the same roles working and bound to 2.0", async () => {
    const old = claimsFor("coordinator", {
      ref: "refs/heads/2.0", environment: "publish-2.0", event_name: "workflow_dispatch",
      workflow_ref: protocol.workflows.v2Pin, job_workflow_ref: protocol.workflows.v2Pin, job_workflow_sha: "b".repeat(40),
    });
    assert.equal(await status("v2-mirror-writer", old), 200);
    assert.equal(await status("v2-mirror-writer", { ...old, ref: "refs/heads/main" }), 403);
  });
});
