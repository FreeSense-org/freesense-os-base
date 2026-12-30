package control

import (
	"crypto/rand"
	"crypto/rsa"
	"strings"
	"testing"
)

func candidatePair(system, packages string, generation uint64) (UpdateOptions, UpdateOptions) {
	systemOptions, packagesOptions := testingPair("1.2.0", system, packages, generation)
	systemOptions.PackageTrain, packagesOptions.PackageTrain = "1.2", "1.2"
	for _, options := range []*UpdateOptions{&systemOptions, &packagesOptions} {
		options.URL = strings.Replace(options.URL, "/packages/1.1/", "/packages/1.2/", 1)
	}
	return systemOptions, packagesOptions
}

func TestCandidateChannelLivesNextToEveryOtherChannel(t *testing.T) {
	key, _ := rsa.GenerateKey(rand.Reader, 2048)
	system, packages := testingPair("1.1.6", strings.Repeat("1", 64), strings.Repeat("2", 64), 20)
	live, err := PublishTesting(liveDevelopmentWithStable(t, key), system, packages)
	if err != nil {
		t.Fatal(err)
	}
	system, packages = candidatePair(strings.Repeat("3", 64), strings.Repeat("4", 64), 60)
	published, err := PublishCandidate(clonePayload(t, live), system, packages)
	if err != nil {
		t.Fatal(err)
	}
	candidate := published.Channels[CandidateChannel]
	if candidate.Name != "rc" || candidate.Description != "FreeSense 1.2 Release Candidate" || candidate.Default ||
		candidate.Version != "1.2.0" || !candidate.System.Verified || !candidate.Packages.Verified {
		t.Fatalf("candidate channel = %+v", candidate)
	}
	if len(published.Channels) != 4 || published.Channels["stable"].Version != "1.1.5" ||
		published.Channels[TestingChannel].Version != "1.1.6" || !published.Channels["devel"].Default {
		t.Fatal("publishing a candidate disturbed another channel")
	}
	if err := ValidateDevelopmentPair(published, "amd64", "amd64"); err != nil {
		t.Fatalf("the next Development publication would refuse this manifest: %v", err)
	}

	// The nightly signs its own document and must carry all of them forward.
	signed, err := MarshalSigned(published, key)
	if err != nil {
		t.Fatal(err)
	}
	fresh := liveDevelopmentWithStable(t, key)
	merged, err := PreserveStable(clonePayload(t, fresh), signed, &key.PublicKey)
	if err != nil {
		t.Fatal(err)
	}
	if err := keepRetained(published, merged); err != nil {
		t.Fatalf("Development cannot publish next to a candidate: %v", err)
	}
	if err := keepRetained(published, live); err == nil || !strings.Contains(err.Error(), "Release Candidate") {
		t.Fatalf("a Development publication dropped the candidate: %v", err)
	}
}

func TestCandidateChannelRollsForwardOnly(t *testing.T) {
	key, _ := rsa.GenerateKey(rand.Reader, 2048)
	system, packages := candidatePair(strings.Repeat("3", 64), strings.Repeat("4", 64), 60)
	first, err := PublishCandidate(liveDevelopmentWithStable(t, key), system, packages)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := PublishCandidate(clonePayload(t, first), system, packages); err != nil {
		t.Fatalf("a rerun failed: %v", err)
	}
	next, nextPackages := candidatePair(strings.Repeat("5", 64), strings.Repeat("6", 64), 61)
	second, err := PublishCandidate(clonePayload(t, first), next, nextPackages)
	if err != nil || second.Channels[CandidateChannel].System.Generation != 61 {
		t.Fatalf("RC2 did not replace RC1: %v", err)
	}
	if _, err := PublishCandidate(clonePayload(t, second), system, packages); err == nil {
		t.Fatal("the candidate channel moved back to RC1")
	}
	if _, err := PublishCandidate(Payload{}, system, packages); err == nil {
		t.Fatal("a candidate was published as the only channel")
	}
}
