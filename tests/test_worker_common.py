from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WorkerVersionValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.shell = shutil.which("sh") or shutil.which("bash")
        if cls.shell is None and os.name == "nt":
            candidate = Path(r"C:\Program Files\Git\bin\bash.exe")
            if candidate.exists():
                cls.shell = str(candidate)

    def validate(self, version: str, train: str) -> subprocess.CompletedProcess[str]:
        if self.shell is None:
            self.skipTest("POSIX shell is unavailable")
        source = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        start = source.index("printf '%s\\n' \"${PRODUCT_VERSION}\"")
        end = source.index('if [ "${STAGE}" = iso ]', start)
        fragment = source[start:end]
        return subprocess.run(
            [self.shell, "-eu", "-c", fragment],
            text=True,
            capture_output=True,
            env={**os.environ, "PRODUCT_VERSION": version, "PACKAGE_TRAIN": train},
            check=False,
        )

    def test_accepts_configured_stable_and_development_versions(self) -> None:
        for version, train in (
            ("1.0.5-RELEASE", "1.0"),
            ("1.1.0-DEVELOPMENT", "1.1"),
            ("1.2.0-RC1", "1.2"),
        ):
            with self.subTest(version=version):
                result = self.validate(version, train)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_mismatched_package_train(self) -> None:
        result = self.validate("1.1.0-DEVELOPMENT", "1.0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not match package train", result.stderr)

    def test_heavy_ports_use_disk_for_every_poudriere_stage(self) -> None:
        common = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        packages = (ROOT / "scripts/runner/stages/packages.sh").read_text(
            encoding="utf-8"
        )
        for value in (
            'TMPFS_BLACKLIST="rust telegraf"',
            "TMPFS_BLACKLIST_TMPDIR=/usr/local/poudriere/data/cache/tmp",
        ):
            with self.subTest(value=value):
                self.assertIn(value, common)
            self.assertNotIn(value, packages)

    def test_delta_shards_use_measured_partition_policy_and_allow_empty_work(self) -> None:
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(encoding="utf-8")
        packages = (ROOT / "scripts/runner/stages/packages.sh").read_text(encoding="utf-8")
        for source, component in ((system, "system"), (packages, "packages")):
            self.assertIn("scripts/partition_roots.py", source)
            self.assertIn(f"--component {component}", source)
            self.assertIn("has no source deltas", source)
            self.assertIn("publish_system_checkpoint shard", source)

    def test_every_stage_that_reads_the_os_definition_also_clones_it(self) -> None:
        """A stage must not read /root/os-definition it never checked out.

        configure_source clones it for the System stage only, while
        configure_signing takes a shard's trust anchor from that checkout for
        System and Optional alike, and both farm stages read partition_roots.py
        and multiarch-shards.json out of it. Every Optional shard therefore died
        at repository-signing-key, on a path no build had reached before.
        """
        import re
        common = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        clone = "clone_exact https://github.com/FreeSense-org/freesense-os-base.git"
        # configure_source acquires its checkouts through acquire_sources.
        self.assertIn("acquire_sources || return 1", common.split("configure_source() {", 1)[1])
        inputs = (ROOT / "scripts/runner/worker-inputs.sh").read_text(encoding="utf-8")
        body = inputs.split("acquire_sources() {", 1)[1].split("\nesac", 1)[0]
        labels = [(m.start(), m.group(1)) for m in re.finditer(r"^ {4}(\w+)\)", body, re.M)]
        self.assertIn("system", [name for _, name in labels])
        branches = {}
        for index, (offset, name) in enumerate(labels):
            stop = labels[index + 1][0] if index + 1 < len(labels) else len(body)
            branches[name] = body[offset:stop]
        self.assertIn(clone, branches["system"], "the case block was not parsed")
        stages = ROOT / "scripts/runner/stages"
        checked = 0
        for stage in sorted(stages.glob("*.sh")):
            source = stage.read_text(encoding="utf-8")
            if not re.search(r"^configure_source$", source, re.M):
                continue  # An assembly stage builds no repository of its own.
            if "/root/os-definition" not in source and "configure_signing" not in common:
                continue
            checked += 1
            with self.subTest(stage=stage.stem):
                self.assertTrue(clone in branches.get(stage.stem, "") or clone in source,
                                f"{stage.name} reads an os-definition that nothing clones")
        self.assertEqual(checked, 2, "expected the System and Optional farm stages")

    def test_optional_package_exclusions_support_product_name_templates(self) -> None:
        packages = (ROOT / "scripts/runner/stages/packages.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("template_origin=$(printf '%s\\n' \"${origin}\" | sed 's/FreeSense/%%PRODUCT_NAME%%/g')", packages)
        self.assertIn("$0 != excluded && $0 != template", packages)

    def test_arm64_poudriere_jail_uses_prebuilt_sealed_tar_with_qemu_xtools(self) -> None:
        common = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        create_jail = common[common.index("create_jail() {") :]
        arm64_case = create_jail.index(
            'if [ "${FREEBSD_TARGET_ARCH}" = aarch64 ] && [ "${EXECUTOR}" = amd64-cross-qemu-user ]; then'
        )
        self.assertIn('service qemu_user_static forcestart', create_jail)
        self.assertIn('binmiscctl lookup aarch64', create_jail)
        self.assertIn('poudriere_cross_args="-X"', create_jail)
        self.assertIn('-v 16.0-CURRENT -m tar=/root/jail-base.txz', create_jail)
        self.assertIn('cp -f /usr/local/bin/qemu-aarch64-static "${jail_root}/usr/local/bin/"', create_jail)
        self.assertIn(
            'qemu-aarch64-static -L "${jail_root}" "${probe}"', create_jail
        )
        self.assertNotIn('-b -J 4', create_jail)



    def test_cloud_assembly_uses_fingerprint_repository_trust(self) -> None:
        cloud = (ROOT / "scripts/runner/stages/cloud.sh").read_text(encoding="utf-8")
        self.assertNotIn('signature_type: "pubkey"', cloud)
        self.assertIn('signature_type: "fingerprints"', cloud)
        self.assertIn('fingerprints: "/tmp/assembly-keys"', cloud)
        self.assertIn(
            'fingerprints: "/usr/local/share/FreeSense/keys/pkg"', cloud
        )
        self.assertIn("FreeBSD: { enabled: no }", cloud)
        self.assertIn("FreeBSD-kmods: { enabled: no }", cloud)
        self.assertIn("REPOS_DIR=/tmp/cloud-repos", cloud)
        self.assertIn("REPOS_DIR=/tmp/assembly-repos", cloud)
        self.assertIn("run_in_cloud_chroot()", cloud)
        self.assertIn("mount -t devfs devfs", cloud)
        self.assertIn('chroot "${cloud_chroot_root}"', cloud)
        self.assertIn("pkg-bootstrap.pkg", cloud)
        self.assertNotIn('pkg -r "${root}"', cloud)

    def test_cloud_assembly_installs_and_validates_platform_packages(self) -> None:
        cloud = (ROOT / "scripts/runner/stages/cloud.sh").read_text(encoding="utf-8")
        for package in (
            "FreeSense-base",
            "FreeSense-kernel-FreeSense",
            "FreeSense-rc",
            "FreeSense-repoc",
            "FreeSense-system",
        ):
            with self.subTest(package=package):
                self.assertIn(package, cloud)
        self.assertIn('${root}/boot/kernel/kernel"', cloud)
        self.assertIn('${root}/boot/kernel/kernel.gz"', cloud)
        self.assertIn("for kernel_module in zfs.ko opensolaris.ko", cloud)
        self.assertIn("for boot_hook in FreeSense-rc FreeSense-rc.shutdown", cloud)
        self.assertIn("install -f -y -r FreeSenseAssembly", cloud)
        self.assertIn('package_owner=$(pkg which "/etc/${boot_hook}")', cloud)
        self.assertIn("*FreeSense-system-*)", cloud)
        self.assertIn('[ -s "${root}/etc/${boot_hook}" ]', cloud)
        self.assertIn('ln -sf FreeSense-rc "${root}/etc/pfSense-rc"', cloud)
        self.assertIn(
            'ln -sf FreeSense-rc.shutdown "${root}/etc/pfSense-rc.shutdown"',
            cloud,
        )

    def test_system_kernel_validation_accepts_compressed_payload(self) -> None:
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(
            encoding="utf-8"
        )
        debug_case = system.index("FreeSense-kernel-debug-*")
        normal_case = system.index("FreeSense-kernel-*)", debug_case)
        self.assertLess(debug_case, normal_case)
        self.assertIn("multiple built kernel packages found", system)
        self.assertIn("boot/kernel/kernel(\\.gz)?$", system)
        self.assertIn('case "${kernel_member}" in', system)
        self.assertIn("gzip -dc /tmp/freesense-built-kernel.gz", system)
        self.assertIn("ELF 64-bit.*ARM aarch64", system)

    def test_the_delta_farm_is_the_only_way_to_build_system(self) -> None:
        workflow = (ROOT / ".github/workflows/component-farm.yml").read_text(
            encoding="utf-8"
        )
        reusable = (ROOT / ".github/workflows/runner-build.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("max-parallel: ${{ fromJSON(inputs.plan).build_host == 'dedicated' && 1 || 9 }}", workflow)
        self.assertIn('farm_layout: delta-v1', workflow)
        self.assertIn('shard_policy_version: dependency-cost-v2', workflow)
        self.assertIn("system_shard_count: '8'", workflow)
        self.assertIn('system_part: finalize', workflow)
        self.assertIn('needs: [prepare, parts]', workflow)
        component = (ROOT / ".github/workflows/system.yml").read_text(encoding="utf-8")
        self.assertIn("uses: ./.github/workflows/component-farm.yml", component)
        for trigger in ("schedule:", "workflow_dispatch:", "workflow_run:"):
            with self.subTest(trigger=trigger):
                self.assertNotIn(trigger, component)
        self.assertIn(
            "freesense-hosted-{0}-{1}-{2}-{3}-{4}",
            reusable,
        )
        self.assertIn("inputs.system_part == 'core'", reusable)
        for part in ("bootstrap", "dependent"):
            with self.subTest(part=part):
                self.assertNotIn(f"system_part == '{part}'", reusable)

    def test_system_farm_checkpoints_are_verified_and_repaired(self) -> None:
        common = (ROOT / "scripts/runner/worker-common.sh").read_text(
            encoding="utf-8"
        )
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(
            encoding="utf-8"
        )
        publish = common[common.index("publish_system_checkpoint() {") :]
        self.assertLess(
            publish.index('upload_immutable "${package}"'),
            publish.index('upload_immutable "${checkpoint_marker}"'),
        )
        for value in (
            'schema_version:"freesense.system-checkpoint/v1"',
            'checkpoint payload differs from its marker',
            'checkpoint package integrity mismatch',
            'checkpoint package metadata mismatch',
        ):
            with self.subTest(value=value):
                self.assertIn(value, common)
        for value in (
            'fetch_system_checkpoint core core',
            'while [ "${shard}" -lt "${SYSTEM_SHARD_COUNT}" ]',
            'merge_package "${package}" "${shard_seed}/All" "${shard_inventory}" "${seed_duplicate_policy}"',
            'seed_poudriere_repository "${shard_seed}"',
            'prepare_system_ports full',
            'phase system-closure-check',
        ):
            with self.subTest(value=value):
                self.assertIn(value, system)

    def test_seeding_opts_the_repository_out_of_pkgclean(self) -> None:
        # pkgclean removes whatever the bulk list does not reach, which is
        # precisely the seed. Without this the next batch rebuilds it from
        # source and the build succeeds -- slowly, and without a word.
        common = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        start = common.index("seed_poudriere_repository() {")
        end = common.index(chr(10) + "}" + chr(10), start)
        seed = common[start:end]
        self.assertIn("FREESENSE_KEEP_SEEDED_PACKAGES=1", seed)
        self.assertIn("export FREESENSE_KEEP_SEEDED_PACKAGES", seed)
        # Only a mirror opts out. The pin-time binary seed is accepted only
        # inside the bulk list's closure, and pkgclean is what prunes Poudriere
        # back to that closure before the repository is composed and signed --
        # so on that path it must still run.
        guard = seed[:seed.index("FREESENSE_KEEP_SEEDED_PACKAGES=1")]
        self.assertIn('if [ -n "${MIRROR_PLAN_OBJECT}" ]; then', guard)
        # Set only once the repository is in place, so a failure part-way
        # through cannot leave the flag on with a half-written seed.
        self.assertLess(seed.index('mv "${staging}" "${repository}"'),
                        seed.index("FREESENSE_KEEP_SEEDED_PACKAGES=1"))

    def test_system_shard_dependency_expansion_fails_closed(self) -> None:
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(
            encoding="utf-8"
        )
        shard_roots = system[
            system.index("write_system_farm_roots() {") :
            system.index("\nprepare_system_ports()", system.index("write_system_farm_roots() {"))
        ]
        self.assertIn('>>"${meta_dependencies}" || {', shard_roots)
        self.assertIn('dependencies contain unresolved variables', shard_roots)
        # The partition step is shared with the delta path, so the function
        # delegates rather than inlining it.
        self.assertIn('partition_system_shard', shard_roots)
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(encoding="utf-8")
        partition = system[system.index("partition_system_shard() {"):]
        partition = partition[:partition.index(chr(10) + "}" + chr(10))]
        self.assertIn('partition_roots.py', partition)
        self.assertIn('--batches-output /tmp/system-shard-batches.json', partition)
        self.assertNotIn('@{}$-', shard_roots)

    def test_the_delta_path_is_opt_in_and_leaves_the_old_one_alone(self) -> None:
        # Nothing passes MIRROR_PLAN_OBJECT yet. Every delta behaviour has to
        # sit behind it, so a build without one is byte-for-byte what it was.
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(encoding="utf-8")
        prepare = system[system.index("prepare_system_ports() {"):]
        prepare = prepare[:prepare.index(chr(10) + "}" + chr(10))]
        for guarded in ("fetch_delta_mirror", "write_delta_bulk system",
                        "prepare_mirror_seed", "seed_poudriere_repository /root/mirror-previous-seed"):
            with self.subTest(guarded=guarded):
                self.assertIn(guarded, prepare)
        # the legacy root list and the legacy seed both survive
        self.assertIn("cp tools/conf/pfPorts/poudriere_system tools/conf/pfPorts/poudriere_bulk",
                      prepare)
        self.assertIn("prepare_merged_binary_seed", prepare)
        self.assertIn('elif [ -n "${BINARY_SEED_OBJECT}" ]; then', prepare)

    def test_the_delta_path_does_not_expand_the_metaports(self) -> None:
        # The metaport expansion discovers the whole System closure. With a
        # sealed plan that would add back every package the mirror provides.
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(encoding="utf-8")
        roots = system[system.index("write_system_farm_roots() {"):]
        roots = roots[:roots.index(chr(10) + "}" + chr(10))]
        delta_at = roots.index('if [ -n "${MIRROR_PLAN_OBJECT}" ]; then')
        # the expansion is the else-branch, so the plan never reaches it
        self.assertLess(delta_at, roots.index("-V RUN_DEPENDS -V LIB_DEPENDS"))
        delta_body = roots[delta_at:roots.index("  else", delta_at)]
        self.assertIn("/tmp/delta-roots", delta_body)
        self.assertNotIn("meta_dependencies", delta_body)

    def test_no_metaport_reaches_a_shard_partition(self) -> None:
        # A metaport depends on its whole component, so a shard holding one
        # rebuilds everything the other seven are already building -- which is
        # how three arm64 shards hit the watchdog. Both root paths drop them.
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(encoding="utf-8")
        roots = system[system.index("write_system_farm_roots() {"):]
        roots = roots[:roots.index(chr(10) + "}" + chr(10))]
        delta = roots[roots.index('if [ -n "${MIRROR_PLAN_OBJECT}" ]'):roots.index("  else")]
        legacy = roots[roots.index("  else"):]
        for name, body in (("delta", delta), ("legacy", legacy)):
            with self.subTest(path=name):
                self.assertIn("/^security" + chr(92) + "/FreeSense$/d", body)
                self.assertIn("/^security" + chr(92) + "/FreeSense-system$/d", body)

    def test_finalize_seeds_both_layers_at_once(self) -> None:
        # seed_poudriere_repository replaces the repository wholesale, so
        # seeding the mirror and then the shard output keeps only the second.
        # finalize has to merge them and seed once.
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(encoding="utf-8")
        final = system[system.index("  finalize)"):]
        final = final[:final.index(chr(10) + "    ;;")]
        self.assertEqual(final.count("seed_poudriere_repository"), 1)
        merge_at = final.index("/root/mirror-repo/All")
        seed_at = final.index("seed_poudriere_repository")
        self.assertLess(merge_at, seed_at, "the mirror must be merged before the seed")
        # and prepare_system_ports must not seed separately on this path; only
        # a whole (dedicated, shardless) build seeds the mirror there.
        prepare = system[system.index("prepare_system_ports() {"):]
        prepare = prepare[:prepare.index(chr(10) + "}" + chr(10))]
        self.assertIn('if [ "${roots_mode}" != full ] || [ "${SYSTEM_PART}" = full ]; then', prepare)

    def test_both_root_paths_reach_the_shard_slice(self) -> None:
        # The delta branch must not return early: the tail after it partitions
        # the roots, handles an empty shard, and copies the shard's slice into
        # poudriere_bulk. Skipping it builds the whole component in every shard.
        system = (ROOT / "scripts/runner/stages/system.sh").read_text(encoding="utf-8")
        roots = system[system.index("write_system_farm_roots() {"):]
        roots = roots[:roots.index(chr(10) + "}" + chr(10))]
        branch = roots.index('if [ -n "${MIRROR_PLAN_OBJECT}" ]; then')
        delta_body = roots[branch:roots.index("  else", branch)]
        self.assertIn("/tmp/delta-roots", delta_body)
        self.assertNotIn("return", delta_body)
        # the shared tail is after the conditional closes, and both reach it
        close = roots.index(chr(10) + "  fi" + chr(10), branch)
        tail = roots[close:]
        self.assertIn("partition_system_shard", tail)
        self.assertIn('cp "${shard_roots}" tools/conf/pfPorts/poudriere_bulk', tail)
        self.assertIn("EMPTY_SOURCE_SHARD=true", tail)

    def test_both_farm_stages_take_the_same_lower_layer(self) -> None:
        # System and Optional must layer on the same bytes. If one seeds the
        # mirror and the other the pin-time binary seed, Optional resolves
        # dependencies against a different lower layer than System built on.
        stages = ROOT / "scripts/runner/stages"
        for stage, component in (("system.sh", "system"), ("packages.sh", "optional")):
            text = (stages / stage).read_text(encoding="utf-8")
            with self.subTest(stage=stage):
                self.assertIn("fetch_delta_mirror", text)
                self.assertIn(f"write_delta_bulk {component}", text)
                # the mirror is the lower layer, with the previous FreeSense
                # repository's unchanged packages on top of it
                self.assertIn("prepare_mirror_seed", text)
                self.assertIn("/root/mirror-previous-seed", text)
                # and the escape check runs wherever the stage builds
                self.assertIn("verify_delta_build", text)
        packages = (stages / "packages.sh").read_text(encoding="utf-8")
        # both build sites are covered, not only the finalize one
        self.assertEqual(packages.count("verify_delta_build"), 2)
        self.assertEqual(packages.count("poudriere_latest_repository"), 2)

    def test_the_mirror_is_bound_to_the_plan_it_was_cut_from(self) -> None:
        # Two independent inputs would let a stale copy-paste seed one
        # snapshot's bytes while building another's roots, with nothing failing
        # because each artifact is internally consistent.
        common = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        fetch = common[common.index("fetch_delta_mirror() {"):]
        fetch = fetch[:fetch.index(chr(10) + "}" + chr(10))]
        # the mirror id comes from the plan, never from a separate input
        self.assertIn("MIRROR_ID=$(jq -r .fingerprint /root/mirror-plan.json)", fetch)
        self.assertNotIn("${MIRROR_ID_INPUT", fetch)
        # and the mirror must name this plan back
        self.assertIn('.inputs.mirror_plan == $object', fetch)
        self.assertIn("/root/mirror-repo/complete.json", fetch)
        # the ports tree must be at the commit the mirror was computed from
        self.assertIn(".ports_commit == $ports", fetch)
        # and the escape check's data must exist before the path can be used
        self.assertIn(".delta_packages", fetch)

    def test_a_delta_bulk_list_refuses_an_unknown_component(self) -> None:
        common = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        bulk = common[common.index("write_delta_bulk() {"):]
        bulk = bulk[:bulk.index(chr(10) + "}" + chr(10))]
        self.assertIn("system|optional", bulk)
        self.assertIn("unknown delta component", bulk)
        self.assertIn("component_roots[$component][]", bulk)
        # an empty root list is a failure, not an empty build
        self.assertIn("no roots to build", bulk)

    def test_system_farm_workers_do_not_receive_the_private_signing_key(self) -> None:
        workflow = (ROOT / ".github/workflows/runner-build.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("name: Render credential-free System farm worker", workflow)
        self.assertIn("FREESENSE_REPO_SIGNING_KEY: ''", workflow)
        for part in ("core", "shard"):
            with self.subTest(part=part):
                self.assertIn(f"inputs.system_part != '{part}'", workflow)
        common = (ROOT / "scripts/runner/worker-common.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn('cp /root/os-definition/config/channel-signing-public.pem /root/sign/repo.pub', common)

    def test_cloud_first_boot_uses_supported_growth_and_sanitization(self) -> None:
        cloud = (ROOT / "scripts/runner/stages/cloud.sh").read_text(encoding="utf-8")
        self.assertIn('growfs_enable="YES"', cloud)
        self.assertIn('growfs_swap_size="0"', cloud)
        self.assertIn('touch "${root}/root/force_growfs"', cloud)
        self.assertNotIn("freesense_growroot", cloud)
        self.assertIn("newfs_msdos -F 32 -c 1 -L FREESENSE ", cloud)
        self.assertNotIn("FREESENSE_EFI", cloud)
        self.assertIn(
            'rm -rf "${root}/var/lib/cloud" "${root}/var/db/cloud-init" \\\n'
            '  "${root}/var/db/entropy"',
            cloud,
        )

    def test_cloud_first_boot_keeps_kernel_on_the_serial_console(self) -> None:
        cloud = (ROOT / "scripts/runner/stages/cloud.sh").read_text(encoding="utf-8")
        for value in (
            'cat >"${root}/boot.config"',
            "-S115200 -Dh",
            'boot_multicons="YES"',
            'boot_serial="YES"',
            'comconsole_speed="115200"',
        ):
            with self.subTest(value=value):
                self.assertIn(value, cloud)
        self.assertNotIn('console="comconsole,vidconsole"', cloud)

    def test_cloud_smoke_uses_writable_uefi_vars_and_effective_ssh_policy(self) -> None:
        smoke = (ROOT / "scripts/runner/smoke-cloud.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("OVMF_VARS_4M.fd", smoke)
        self.assertIn('format=raw,file=${work}/OVMF_VARS-two.fd', smoke)
        self.assertIn("prepare_qga()", smoke)
        self.assertIn("shutdown_guest()", smoke)
        self.assertEqual(smoke.count("shutdown_guest 10022"), 2)
        self.assertIn('shutdown_guest 10023 "two-NIC UEFI boot"', smoke)
        self.assertIn("/sbin/shutdown -p now", smoke)
        self.assertIn("-device virtio-serial-pci", smoke)
        self.assertIn("name=org.qemu.guest_agent.0", smoke)
        self.assertEqual(smoke.count('"${qga_args[@]}"'), 2)
        self.assertIn("sshd -T", smoke)
        self.assertIn("passwordauthentication no", smoke)
        self.assertIn("ssh_args=(ssh -q ", smoke)
        self.assertNotIn("ssh_args=(-q ", smoke)
        self.assertIn("'status: done'|'status: degraded'", smoke)
        self.assertIn("virtual_size_gib * 95 * 1024 * 1024 / 100", smoke)
        self.assertIn("virtual_size * 95 / 100", smoke)
        self.assertNotIn(
            'df -k / | awk \'NR == 2 {print \\$2}\')" -gt',
            smoke,
        )
        self.assertNotIn(
            'zpool list -Hp -o size FreeSense)" -gt ${virtual_size}',
            smoke,
        )
        self.assertIn("diagnose_ssh_timeout()", smoke)
        self.assertIn("forwarded TCP/${port} is reachable", smoke)
        self.assertIn("verbose public-key attempt for ${user}", smoke)
        self.assertIn("for user in admin root", smoke)
        self.assertIn("IdentitiesOnly=yes", smoke)
        self.assertIn("qga_exec()", smoke)
        self.assertIn("guest-exec-status", smoke)
        self.assertIn("client.settimeout(45)", smoke)
        self.assertIn("package and cloud-init versions", smoke)
        self.assertIn("userdata sources and FreeSense state", smoke)
        self.assertIn("/usr/bin/sockstat -46 -l", smoke)
        self.assertIn("/sbin/pfctl -vvsr", smoke)
        self.assertIn("service qemu-guest-agent status", smoke)
        self.assertIn("open-vm-tools-nox11", smoke)
        self.assertIn("cloud-init query userdata", smoke)
        self.assertIn("FreeSense-cloud-init", smoke)
        self.assertIn("/var/lib/cloud/instance/user-data.txt", smoke)
        self.assertIn("/var/db/freesense-cloud-init/instance.json", smoke)
        self.assertIn("/root/.ssh/authorized_keys", smoke)
        self.assertIn("--failure-dir", smoke)
        self.assertIn("package_failure_artifacts()", smoke)
        self.assertIn("disk-post-boot.qcow2", smoke)
        self.assertIn("images/published-", smoke)
        self.assertNotIn('cp -f "${work}/id" ', smoke)

    def test_poudriere_failure_emits_the_exact_error_log(self) -> None:
        if self.shell is None:
            self.skipTest("POSIX shell is unavailable")
        source = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        start = source.index("run_poudriere_build()")
        end = source.index("\npackage_metadata()", start)
        fragment = source[start:end]
        with tempfile.TemporaryDirectory() as directory:
            error_directory = Path(directory, "run", "logs", "errors")
            error_directory.mkdir(parents=True)
            Path(error_directory, "rust.log").write_text(
                "exact rust extraction failure\n", encoding="utf-8"
            )
            result = subprocess.run(
                [
                    self.shell,
                    "-eu",
                    "-c",
                    fragment + "\nrun_poudriere_build sh -c 'exit 7'",
                ],
                text=True,
                capture_output=True,
                env={**os.environ, "POUDRIERE_LOGS_ROOT": directory},
                check=False,
            )
        self.assertEqual(result.returncode, 7)
        self.assertIn("exact rust extraction failure", result.stderr)
        self.assertIn("failure diagnostics end status=7", result.stderr)

    def test_repository_verifier_uses_portable_pkg_checksum(self) -> None:
        shell = shutil.which("bash") or self.shell
        if shell is None or shutil.which("jq") is None:
            self.skipTest("pipefail-capable shell or jq is unavailable")
        checksum = "2$" + "y" * 103

        def shell_path(path: Path) -> str:
            value = path.as_posix()
            if os.name == "nt" and len(value) >= 3 and value[1:3] == ":/":
                return f"/{value[0].lower()}/{value[3:]}"
            return value

        source = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        start = source.index("verify_repository()")
        end = source.index("\n)\n", start) + 3  # a subshell function: ( ... )
        fragment = source[start:end]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = root / "repository"
            package_directory = repository / "All"
            package_directory.mkdir(parents=True)
            package = package_directory / "fixture-1.pkg"
            package.write_text("verified payload\n", encoding="utf-8")
            catalog = json.dumps({
                "name": "fixture",
                "version": "1",
                "origin": "devel/fixture",
                "repopath": "All/fixture-1.pkg",
                "sum": checksum,
            }).encode() + b"\n"
            with tarfile.open(repository / "packagesite.pkg", "w") as archive:
                for name, content in (
                    ("packagesite.yaml", catalog),
                    ("packagesite.yaml.sig", b"test signature"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(content)
                    archive.addfile(info, io.BytesIO(content))
            trusted_key = root / "repo.pub"
            trusted_key.write_text("test key", encoding="utf-8")
            fragment = fragment.replace(
                "/root/sign/repo.pub", shell_path(trusted_key)
            )
            mocks = """
sha256() { printf '%064d\\n' 0; }
openssl() { return 0; }
pkg() {
  test "$1" = checksum && test "$2" = -q && test "$3" = -c
  test "$4" = "$PKG_TEST_CHECKSUM"
  test "$(cat "$5")" = 'verified payload'
}
"""
            command = [
                shell,
                "-eu",
                "-c",
                mocks + fragment + '\nverify_repository "$REPOSITORY"',
            ]
            environment = {
                **os.environ,
                "PKG_TEST_CHECKSUM": checksum,
                "REPOSITORY": shell_path(repository),
            }
            result = subprocess.run(
                command,
                text=True,
                capture_output=True,
                env=environment,
                check=False,
            )
            package.write_text("tampered payload\n", encoding="utf-8")
            tampered = subprocess.run(
                command,
                text=True,
                capture_output=True,
                env=environment,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(tampered.returncode, 0)
        self.assertIn("checksum does not match", tampered.stderr)

    def test_only_a_non_amd64_binary_seed_must_carry_rust(self) -> None:
        if shutil.which("jq") is None:
            self.skipTest("jq is unavailable")
        source = (ROOT / "scripts/runner/worker-common.sh").read_text(encoding="utf-8")
        start = source.index("load_binary_seed() {")
        start = source.index("jq -e --arg abi \"${ABI}\" '", start) + len("jq -e --arg abi \"${ABI}\" '")
        program = source[start:source.index("' /root/binary-seed/provenance.json", start)]

        def accepted(abi: str, names: list[str]) -> bool:
            packages = [{"name": name, "origin": f"lang/{name}", "abi": abi,
                         "file": f"All/{name}-1.pkg", "sha256": "0" * 64} for name in names]
            seed = {"schema_version": "freesense.binary-seed/v1", "abi": abi, "packages": packages}
            return subprocess.run(["jq", "-e", "--arg", "abi", abi, program], input=json.dumps(seed),
                                  text=True, capture_output=True, check=False).returncode == 0

        self.assertTrue(accepted("FreeBSD:16:amd64", ["perl5"]))
        self.assertFalse(accepted("FreeBSD:16:aarch64", ["perl5"]))
        self.assertTrue(accepted("FreeBSD:16:aarch64", ["perl5", "rust"]))
