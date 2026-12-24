// Package control owns the small mutable control plane above immutable R2
// artifacts: build generations and the signed repository-channel manifest.
package control

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"net/url"
	"regexp"
	"strings"
	"time"

	"github.com/FreeSense-org/freesense-os-base/internal/store"
)

const (
	GenerationSchema = "freesense.generation/v1"
	EnvelopeSchema   = "freesense.repositories/v3"
	PayloadSchema    = "freesense.channels/v3"
	ManifestKey      = "repos.manifest.json"
)

var fingerprintPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)
var releaseVersionPattern = regexp.MustCompile(`^([0-9]+)\.([0-9]+)\.([0-9]+)$`)

type Generation struct {
	SchemaVersion string `json:"schema_version"`
	Fingerprint   string `json:"fingerprint"`
	Generation    uint64 `json:"generation"`
}

type Envelope struct {
	SchemaVersion string `json:"schema_version"`
	Payload       string `json:"payload"`
	Signature     string `json:"signature"`
}

type Payload struct {
	SchemaVersion string             `json:"schema_version"`
	Channels      map[string]Channel `json:"channels"`
}

type Channel struct {
	Name         string     `json:"name"`
	Description  string     `json:"description"`
	Version      string     `json:"version"`
	PackageTrain string     `json:"package_train"`
	ABI          string     `json:"abi"`
	AltABI       string     `json:"altabi"`
	Architecture string     `json:"architecture,omitempty"`
	PackageArch  string     `json:"package_arch,omitempty"`
	Default      bool       `json:"default"`
	System       *Component `json:"system,omitempty"`
	Packages     *Component `json:"packages,omitempty"`
}

type Component struct {
	Fingerprint        string    `json:"fingerprint"`
	SystemFingerprint  string    `json:"system_fingerprint,omitempty"`
	FreeBSDPinID       string    `json:"freebsd_pin_id"`
	BuiltAgainstSystem string    `json:"built_against_system,omitempty"`
	OSVersion          uint64    `json:"osversion,omitempty"`
	URL                string    `json:"url"`
	Generation         uint64    `json:"generation"`
	PublishedAt        time.Time `json:"published_at"`
	Verified           bool      `json:"verified"`
}

type UpdateOptions struct {
	Channel     string
	Component   string
	Fingerprint string
	// SystemFingerprint binds a packages component to the exact system it was
	// selected with. It must be empty for system publications.
	SystemFingerprint string
	// BuiltAgainstSystem preserves the immutable System used to build packages,
	// even when a same-pin package repository is selected with a newer System.
	BuiltAgainstSystem  string
	FreeBSDPinID        string
	URL                 string
	Generation          uint64
	Version             string
	PackageTrain        string
	ABI                 string
	AltABI              string
	Architecture        string
	PackageArch         string
	DeclareArchitecture bool
	OSVersion           uint64
	PublishedAt         time.Time
}

// SealStable publishes one complete immutable Stable-train System/Packages pair. A
// later call may advance stable to a strictly newer patch, but can never rewrite
// a published version or move the channel backwards.
func SealStable(payload Payload, system, packages UpdateOptions) (Payload, error) {
	payload, desired, err := releasePair(payload, system, packages)
	if err != nil {
		return Payload{}, err
	}
	desired.Name = "stable"
	// The label names the release line ("FreeSense 1.1 Stable"); the exact
	// version is shown next to it by the WebUI.
	desired.Description = "FreeSense " + desired.PackageTrain + " Stable"

	if payload.Channels == nil {
		payload.Channels = map[string]Channel{}
	}
	if existing, ok := payload.Channels["stable"]; ok {
		desired.Default = existing.Default
		// A rerun of an already sealed version keeps the label it was signed
		// with, so the label change never turns a rerun into a rewrite.
		if existing.Version == desired.Version {
			desired.Description = existing.Description
		}
		if existing.Version == desired.Version && existing.Name == desired.Name && existing.Description == desired.Description &&
			existing.PackageTrain == desired.PackageTrain && existing.ABI == desired.ABI &&
			existing.AltABI == desired.AltABI && existing.Default == desired.Default &&
			componentIdentityEqual(existing.System, desired.System) &&
			componentIdentityEqual(existing.Packages, desired.Packages) &&
			existing.System.Verified && existing.Packages.Verified {
			return payload, nil
		}
		if existing.Version == desired.Version {
			return Payload{}, errors.New("an immutable stable version cannot be rewritten")
		}
		if !stableAdvances(existing.Version, desired.Version) {
			return Payload{}, errors.New("stable release must advance to a newer version")
		}
	}
	desired.Default = true
	for _, channel := range payload.Channels {
		if channel.Default {
			desired.Default = false
			break
		}
	}
	payload.SchemaVersion = PayloadSchema
	payload.Channels["stable"] = desired
	return payload, nil
}

// TestingChannel is the rolling pre-release of the Stable train: nightly
// builds of its RELENG maintenance branch, versioned as the next patch
// (docs/release-policy.md). It is never the default channel.
const TestingChannel = "testing"

// PublishTesting replaces the Testing channel with one verified System/Packages
// pair of the Stable train. Unlike Stable it is rolling, but it never moves
// backwards: installed devices refuse a manifest in which any channel's version
// drops, and they refuse a selected channel whose generation drops.
func PublishTesting(payload Payload, system, packages UpdateOptions) (Payload, error) {
	return publishPreRelease(payload, system, packages, TestingChannel, "Testing")
}

// CandidateChannel offers the release candidates of the coming release
// (docs/release-policy.md, R10). Like Testing it is never the default channel
// and never moves backwards.
const CandidateChannel = "rc"

// PublishCandidate replaces the release candidate channel with one verified
// System/Packages pair. Candidates of one release share its version, so the
// build generation orders them.
func PublishCandidate(payload Payload, system, packages UpdateOptions) (Payload, error) {
	return publishPreRelease(payload, system, packages, CandidateChannel, "Release Candidate")
}

func publishPreRelease(payload Payload, system, packages UpdateOptions, name, label string) (Payload, error) {
	payload, desired, err := releasePair(payload, system, packages)
	if err != nil {
		return Payload{}, err
	}
	desired.Name = name
	desired.Description = "FreeSense " + desired.PackageTrain + " " + label
	desired.Default = false
	if payload.Channels == nil {
		payload.Channels = map[string]Channel{}
	}
	if existing, ok := payload.Channels[name]; ok {
		if existing.Version != desired.Version && !stableAdvances(existing.Version, desired.Version) {
			return Payload{}, fmt.Errorf("the %s channel cannot move to an older version", label)
		}
		if existing.Version == desired.Version && pairGeneration(desired) < pairGeneration(existing) {
			return Payload{}, fmt.Errorf("the %s channel cannot move to an older generation", label)
		}
		if existing.Version == desired.Version && existing.Description == desired.Description &&
			existing.PackageTrain == desired.PackageTrain && existing.ABI == desired.ABI &&
			existing.AltABI == desired.AltABI && !existing.Default &&
			componentIdentityEqual(existing.System, desired.System) &&
			componentIdentityEqual(existing.Packages, desired.Packages) &&
			existing.System.Verified && existing.Packages.Verified {
			return payload, nil
		}
	}
	// Devices need exactly one default channel; a pre-release is never it.
	hasDefault := false
	for other, channel := range payload.Channels {
		if other != name && channel.Default {
			hasDefault = true
		}
	}
	if !hasDefault {
		return Payload{}, fmt.Errorf("the %s channel needs a published default channel next to it", label)
	}
	payload.SchemaVersion = PayloadSchema
	payload.Channels[name] = desired
	return payload, nil
}

// releasePair checks and verifies one Stable-train System/Packages pair. It
// returns the pair as a channel (named devel until the caller renames it) and
// the existing payload, migrated to the current schema.
func releasePair(payload Payload, system, packages UpdateOptions) (Payload, Channel, error) {
	if system.Component != "system" || packages.Component != "packages" {
		return Payload{}, Channel{}, errors.New("stable release requires System and Packages components")
	}
	if system.PackageTrain == "" || system.PackageTrain != packages.PackageTrain {
		return Payload{}, Channel{}, errors.New("stable release components must use one package train")
	}
	versionMatch := releaseVersionPattern.FindStringSubmatch(system.Version)
	if system.Version != packages.Version || len(versionMatch) != 4 ||
		versionMatch[1]+"."+versionMatch[2] != system.PackageTrain {
		return Payload{}, Channel{}, errors.New("stable release version must exactly match its package train")
	}
	if system.FreeBSDPinID != packages.FreeBSDPinID ||
		packages.SystemFingerprint != system.Fingerprint {
		return Payload{}, Channel{}, errors.New("sealed stable release has incompatible component bindings")
	}
	// An older channel cannot be mixed into the v3 envelope. Replace the legacy
	// development selection rather than
	// carrying unsigned compatibility assumptions into the new schema.
	if payload.SchemaVersion == "freesense.channels/v1" || payload.SchemaVersion == "freesense.channels/v2" {
		payload = Payload{SchemaVersion: PayloadSchema, Channels: map[string]Channel{}}
	}
	for _, channel := range payload.Channels {
		if channel.System != nil && !fingerprintPattern.MatchString(channel.System.FreeBSDPinID) {
			return Payload{}, Channel{}, errors.New("existing channels must migrate to FreeBSD pin identities before sealing stable")
		}
		if channel.Packages != nil &&
			(!fingerprintPattern.MatchString(channel.Packages.FreeBSDPinID) ||
				!fingerprintPattern.MatchString(channel.Packages.BuiltAgainstSystem)) {
			return Payload{}, Channel{}, errors.New("existing channels must migrate package compatibility before sealing stable")
		}
	}
	working := Payload{Channels: map[string]Channel{}}
	var err error
	working, err = Update(working, system)
	if err != nil {
		return Payload{}, Channel{}, err
	}
	working, err = Verify(working, "system", system.Fingerprint)
	if err != nil {
		return Payload{}, Channel{}, err
	}
	working, err = Update(working, packages)
	if err != nil {
		return Payload{}, Channel{}, err
	}
	working, err = Verify(working, "packages", packages.Fingerprint)
	if err != nil {
		return Payload{}, Channel{}, err
	}
	return payload, working.Channels["devel"], nil
}

func ReserveGeneration(ctx context.Context, backend store.Backend, fingerprint string, proposed uint64) (Generation, bool, error) {
	if !fingerprintPattern.MatchString(fingerprint) || proposed == 0 {
		return Generation{}, false, errors.New("generation requires a SHA-256 fingerprint and a positive proposed value")
	}
	wanted := Generation{SchemaVersion: GenerationSchema, Fingerprint: fingerprint, Generation: proposed}
	data, err := json.Marshal(wanted)
	if err != nil {
		return Generation{}, false, err
	}
	key := "state/generations/" + fingerprint + ".json"
	_, created, err := backend.PutIfAbsent(ctx, key, store.BytesContent(append(data, '\n')))
	if err != nil {
		return Generation{}, false, err
	}
	if created {
		return wanted, true, nil
	}
	existing, err := backend.Get(ctx, key)
	if err != nil {
		return Generation{}, false, err
	}
	var got Generation
	if err := json.Unmarshal(existing.Data, &got); err != nil {
		return Generation{}, false, fmt.Errorf("decode existing generation: %w", err)
	}
	if got.SchemaVersion != GenerationSchema || got.Fingerprint != fingerprint || got.Generation == 0 {
		return Generation{}, false, errors.New("existing generation record conflicts with its fingerprint")
	}
	return got, false, nil
}

func ParsePrivateKey(data []byte) (*rsa.PrivateKey, error) {
	block, _ := pem.Decode(data)
	if block == nil {
		return nil, errors.New("signing key is not PEM")
	}
	if key, err := x509.ParsePKCS1PrivateKey(block.Bytes); err == nil {
		return key, nil
	}
	parsed, err := x509.ParsePKCS8PrivateKey(block.Bytes)
	if err != nil {
		return nil, errors.New("signing key is neither PKCS#1 nor PKCS#8 RSA")
	}
	key, ok := parsed.(*rsa.PrivateKey)
	if !ok {
		return nil, errors.New("channel signing key must be RSA")
	}
	return key, nil
}

func ParsePublicKey(data []byte) (*rsa.PublicKey, error) {
	block, rest := pem.Decode(data)
	if block == nil || len(strings.TrimSpace(string(rest))) != 0 {
		return nil, errors.New("public key must contain exactly one PEM block")
	}
	if block.Type == "PUBLIC KEY" {
		parsed, err := x509.ParsePKIXPublicKey(block.Bytes)
		if err != nil {
			return nil, errors.New("invalid public key")
		}
		key, ok := parsed.(*rsa.PublicKey)
		if !ok || key.N.BitLen() < 2048 {
			return nil, errors.New("public key must be RSA with at least 2048 bits")
		}
		return key, nil
	}
	if block.Type == "RSA PUBLIC KEY" {
		key, err := x509.ParsePKCS1PublicKey(block.Bytes)
		if err != nil || key.N.BitLen() < 2048 {
			return nil, errors.New("invalid RSA public key")
		}
		return key, nil
	}
	return nil, errors.New("unsupported public key PEM block")
}

func MarshalSigned(payload Payload, privateKey *rsa.PrivateKey) ([]byte, error) {
	if privateKey == nil {
		return nil, errors.New("private signing key is required")
	}
	payload.SchemaVersion = PayloadSchema
	if payload.Channels == nil {
		payload.Channels = map[string]Channel{}
	}
	raw, err := json.Marshal(payload)
	if err != nil {
		return nil, err
	}
	digest := sha256.Sum256(raw)
	signature, err := rsa.SignPKCS1v15(rand.Reader, privateKey, crypto.SHA256, digest[:])
	if err != nil {
		return nil, err
	}
	envelope := Envelope{
		SchemaVersion: EnvelopeSchema,
		Payload:       base64.StdEncoding.EncodeToString(raw),
		Signature:     base64.StdEncoding.EncodeToString(signature),
	}
	encoded, err := json.MarshalIndent(envelope, "", "  ")
	return append(encoded, '\n'), err
}

func ParseSigned(data []byte, publicKey *rsa.PublicKey) (Payload, error) {
	if publicKey == nil {
		return Payload{}, errors.New("public verification key is required")
	}
	var envelope Envelope
	if err := json.Unmarshal(data, &envelope); err != nil {
		return Payload{}, fmt.Errorf("decode channel envelope: %w", err)
	}
	if envelope.SchemaVersion != EnvelopeSchema {
		return Payload{}, fmt.Errorf("unsupported channel envelope %q", envelope.SchemaVersion)
	}
	raw, err := base64.StdEncoding.Strict().DecodeString(envelope.Payload)
	if err != nil {
		return Payload{}, errors.New("channel payload is not canonical base64")
	}
	signature, err := base64.StdEncoding.Strict().DecodeString(envelope.Signature)
	if err != nil {
		return Payload{}, errors.New("channel signature is not canonical base64")
	}
	digest := sha256.Sum256(raw)
	if err := rsa.VerifyPKCS1v15(publicKey, crypto.SHA256, digest[:], signature); err != nil {
		return Payload{}, errors.New("channel manifest signature is invalid")
	}
	var payload Payload
	if err := json.Unmarshal(raw, &payload); err != nil {
		return Payload{}, fmt.Errorf("decode signed channel payload: %w", err)
	}
	if (payload.SchemaVersion != PayloadSchema && payload.SchemaVersion != "freesense.channels/v2" && payload.SchemaVersion != "freesense.channels/v1") || payload.Channels == nil {
		return Payload{}, errors.New("signed channel payload has an unsupported schema")
	}
	return payload, nil
}

func Update(payload Payload, options UpdateOptions) (Payload, error) {
	if options.Architecture == "" && options.PackageArch == "" && regexp.MustCompile(`^FreeBSD:[0-9]+:amd64$`).MatchString(options.ABI) {
		options.Architecture, options.PackageArch = "amd64", "amd64"
	}
	if options.Channel != "devel" {
		return Payload{}, errors.New("build publication may update only devel")
	}
	if options.Component != "system" && options.Component != "packages" {
		return Payload{}, errors.New("component must be system or packages")
	}
	if !fingerprintPattern.MatchString(options.Fingerprint) || options.Generation == 0 {
		return Payload{}, errors.New("component identity is invalid")
	}
	if !fingerprintPattern.MatchString(options.FreeBSDPinID) {
		return Payload{}, errors.New("component requires an exact FreeBSD pin identity")
	}
	if options.Component == "packages" && !fingerprintPattern.MatchString(options.SystemFingerprint) {
		return Payload{}, errors.New("packages publication requires an exact system fingerprint binding")
	}
	if options.Component == "packages" && !fingerprintPattern.MatchString(options.BuiltAgainstSystem) {
		return Payload{}, errors.New("packages publication requires its immutable build System")
	}
	if options.Component == "system" && options.SystemFingerprint != "" {
		return Payload{}, errors.New("system publication must not have a system fingerprint binding")
	}
	if options.Component == "system" && options.BuiltAgainstSystem != "" {
		return Payload{}, errors.New("system publication must not have a package build binding")
	}
	if options.Component == "system" {
		abiMatch := regexp.MustCompile(`^FreeBSD:([0-9]+):(amd64|aarch64)$`).FindStringSubmatch(options.ABI)
		var abiMajor uint64
		if len(abiMatch) != 3 {
			return Payload{}, errors.New("system publication requires a valid FreeBSD ABI")
		}
		if _, err := fmt.Sscanf(abiMatch[1], "%d", &abiMajor); err != nil ||
			options.OSVersion < abiMajor*100000 || options.OSVersion >= (abiMajor+1)*100000 {
			return Payload{}, errors.New("system publication requires an exact OSVERSION matching its ABI")
		}
	} else if options.OSVersion != 0 {
		return Payload{}, errors.New("packages publication must not declare a System OSVERSION")
	}
	validMapping := options.Architecture == "amd64" && options.PackageArch == "amd64" &&
		options.ABI == "FreeBSD:16:amd64" && options.AltABI == "freebsd:16:x86:64" ||
		options.Architecture == "arm64" && options.PackageArch == "aarch64" &&
			options.ABI == "FreeBSD:16:aarch64" && options.AltABI == "freebsd:16:aarch64:64"
	if !validMapping {
		return Payload{}, errors.New("component architecture, ABI, and package architecture conflict")
	}
	if !regexp.MustCompile(`^[0-9]+\.[0-9]+$`).MatchString(options.PackageTrain) || options.ABI == "" || options.AltABI == "" {
		return Payload{}, errors.New("package train and ABI fields are required")
	}
	if !releaseVersionPattern.MatchString(options.Version) || !strings.HasPrefix(options.Version, options.PackageTrain+".") {
		return Payload{}, errors.New("release version must be exact and belong to the package train")
	}
	expectedPath := fmt.Sprintf("/v1/artifacts/system/%s/%s", options.Fingerprint, options.PackageArch)
	if options.Component == "packages" {
		expectedPath = fmt.Sprintf("/v1/artifacts/packages/%s/%s/%s", options.PackageTrain, options.Fingerprint, options.PackageArch)
	}
	parsedURL, err := url.Parse(options.URL)
	if err != nil || parsedURL.Scheme != "https" || parsedURL.Host != "pkg.freesense.org" ||
		parsedURL.Path != expectedPath || parsedURL.RawQuery != "" || parsedURL.Fragment != "" || parsedURL.User != nil {
		return Payload{}, errors.New("component URL must exactly match its immutable pkg.freesense.org artifact")
	}
	if options.PublishedAt.IsZero() {
		return Payload{}, errors.New("published time is required")
	}
	if payload.Channels == nil {
		payload.Channels = map[string]Channel{}
	}
	channel := payload.Channels[options.Channel]
	if options.Component == "packages" {
		if channel.System == nil || channel.System.Fingerprint != options.SystemFingerprint ||
			channel.System.FreeBSDPinID != options.FreeBSDPinID {
			return Payload{}, errors.New("packages publication is not bound to the current devel system")
		}
	}
	artifactURL := strings.TrimSuffix(options.URL, "/")
	if channelMetadataMatches(channel, options) {
		existing, err := componentOf(&channel, options.Component)
		if err != nil {
			return Payload{}, err
		}
		builtAgainstSystem := ""
		if options.Component == "packages" {
			builtAgainstSystem = options.BuiltAgainstSystem
		}
		osVersion := uint64(0)
		if options.Component == "system" {
			osVersion = options.OSVersion
		}
		if componentIdentityMatches(existing, options.Fingerprint, options.SystemFingerprint,
			options.FreeBSDPinID, builtAgainstSystem, osVersion, artifactURL, options.Generation) {
			// A retry of the same publication must not restart its soak or discard
			// successful integration verification.
			return payload, nil
		}
	}
	channel.Name = "devel"
	channel.Description = "Development version"
	channel.Version = options.Version
	channel.PackageTrain = options.PackageTrain
	channel.ABI = options.ABI
	channel.AltABI = options.AltABI
	// Keep the legacy amd64 payload byte-compatible; architecture-qualified
	// manifests set these fields explicitly through UpdateOptions.
	if options.DeclareArchitecture || options.Architecture != "amd64" || options.PackageArch != "amd64" {
		channel.Architecture = options.Architecture
		channel.PackageArch = options.PackageArch
	}
	channel.Default = true
	component := &Component{
		Fingerprint:       options.Fingerprint,
		SystemFingerprint: options.SystemFingerprint,
		FreeBSDPinID:      options.FreeBSDPinID,
		OSVersion:         options.OSVersion,
		URL:               artifactURL,
		Generation:        options.Generation,
		PublishedAt:       options.PublishedAt.UTC(),
		Verified:          false,
	}
	if options.Component == "packages" {
		component.BuiltAgainstSystem = options.BuiltAgainstSystem
	}
	if options.Component == "system" {
		previousSystem := channel.System
		previousPackages := channel.Packages
		channel.System = component
		// Optional packages are compatible with every System produced from the
		// same pinned FreeBSD closure. Keep the independently built repository and
		// move only its selected-system pointer; the original build System remains
		// recorded separately for auditability.
		if previousSystem != nil && previousPackages != nil &&
			previousPackages.FreeBSDPinID == component.FreeBSDPinID {
			copy := *previousPackages
			copy.SystemFingerprint = component.Fingerprint
			channel.Packages = &copy
		} else {
			channel.Packages = nil
		}
	} else {
		channel.Packages = component
	}
	payload.SchemaVersion = PayloadSchema
	payload.Channels[options.Channel] = channel
	// The first stable seal is initially the default. As soon as rolling development is
	// published, devel becomes the one default without changing stable artifacts.
	for name, other := range payload.Channels {
		if name != options.Channel && other.Default {
			other.Default = false
			payload.Channels[name] = other
		}
	}
	return payload, nil
}

func ManifestKeyForPackageArch(packageArch string, qualified bool) (string, error) {
	if packageArch != "amd64" && packageArch != "aarch64" {
		return "", errors.New("unsupported package architecture")
	}
	if packageArch == "amd64" && !qualified {
		return ManifestKey, nil
	}
	return fmt.Sprintf("repos.%s.manifest.json", packageArch), nil
}

func Verify(payload Payload, component, fingerprint string) (Payload, error) {
	channel, ok := payload.Channels["devel"]
	if !ok {
		return Payload{}, errors.New("devel channel does not exist")
	}
	target, err := componentOf(&channel, component)
	if err != nil {
		return Payload{}, err
	}
	if target == nil || target.Fingerprint != fingerprint {
		return Payload{}, errors.New("verification target is no longer current")
	}
	if component == "packages" {
		if err := validatePackageBinding(channel, target); err != nil {
			return Payload{}, err
		}
	}
	target.Verified = true
	payload.Channels["devel"] = channel
	return payload, nil
}

// ValidateDevelopmentPair checks a complete architecture-qualified manifest
// without mutating it. Callers use this before signing locally prepared pair
// documents; publication remains a separate operation.
func ValidateDevelopmentPair(payload Payload, architecture, packageArch string) error {
	expectedABI := map[string]string{"amd64": "FreeBSD:16:amd64", "arm64": "FreeBSD:16:aarch64"}[architecture]
	expectedAltABI := map[string]string{"amd64": "freebsd:16:x86:64", "arm64": "freebsd:16:aarch64:64"}[architecture]
	channel, ok := payload.Channels["devel"]
	// A Development manifest may carry the immutable Stable channel and the
	// pre-release channels (Testing, Release Candidate) next to devel, so a
	// Development publication never removes them. Exactly one channel is the
	// default, and never a pre-release.
	stable, hasStable := payload.Channels["stable"]
	wantChannels, develDefault := 1, true
	if hasStable {
		wantChannels, develDefault = 2, !stable.Default
		if err := validateRetainedStable(stable, architecture, packageArch, expectedABI, expectedAltABI); err != nil {
			return err
		}
	}
	for name, label := range preReleaseChannels {
		if channel, ok := payload.Channels[name]; ok {
			wantChannels++
			if err := validateRetainedPreRelease(channel, name, label, architecture, packageArch, expectedABI, expectedAltABI); err != nil {
				return err
			}
		}
	}
	if !ok || len(payload.Channels) != wantChannels || channel.Name != "devel" || channel.Description != "Development version" || channel.Default != develDefault ||
		channel.Architecture != architecture || channel.PackageArch != packageArch ||
		(channel.Architecture == "amd64" && channel.PackageArch != "amd64") ||
		(channel.Architecture == "arm64" && channel.PackageArch != "aarch64") ||
		!releaseVersionPattern.MatchString(channel.Version) || !strings.HasPrefix(channel.Version, channel.PackageTrain+".") ||
		channel.ABI != expectedABI || channel.AltABI != expectedAltABI ||
		channel.System == nil || channel.Packages == nil || !channel.System.Verified || !channel.Packages.Verified {
		return errors.New("incomplete architecture-qualified Development pair")
	}
	if !fingerprintPattern.MatchString(channel.System.Fingerprint) ||
		!fingerprintPattern.MatchString(channel.Packages.Fingerprint) ||
		!fingerprintPattern.MatchString(channel.System.FreeBSDPinID) ||
		!fingerprintPattern.MatchString(channel.Packages.FreeBSDPinID) ||
		channel.System.SystemFingerprint != "" || channel.System.BuiltAgainstSystem != "" ||
		channel.Packages.SystemFingerprint != channel.System.Fingerprint ||
		!fingerprintPattern.MatchString(channel.Packages.BuiltAgainstSystem) ||
		channel.System.URL != fmt.Sprintf("https://pkg.freesense.org/v1/artifacts/system/%s/%s", channel.System.Fingerprint, packageArch) ||
		channel.Packages.URL != fmt.Sprintf("https://pkg.freesense.org/v1/artifacts/packages/%s/%s/%s", channel.PackageTrain, channel.Packages.Fingerprint, packageArch) ||
		channel.System.Generation == 0 || channel.Packages.Generation == 0 || channel.System.OSVersion == 0 ||
		channel.System.PublishedAt.IsZero() || channel.Packages.PublishedAt.IsZero() ||
		!channel.System.PublishedAt.Equal(channel.Packages.PublishedAt) ||
		channel.System.FreeBSDPinID != channel.Packages.FreeBSDPinID {
		return errors.New("invalid Development component identity")
	}
	return validatePackageBinding(channel, channel.Packages)
}

// validateRetainedStable checks the Stable channel carried alongside devel.
// It was sealed and verified by stable publication; here it only has to be a
// complete, internally consistent pair for this architecture.
func validateRetainedStable(channel Channel, architecture, packageArch, abi, altABI string) error {
	invalid := errors.New("invalid retained Stable channel")
	if channel.Name != "stable" || !releaseVersionPattern.MatchString(channel.Version) ||
		!strings.HasPrefix(channel.Version, channel.PackageTrain+".") ||
		channel.ABI != abi || channel.AltABI != altABI ||
		(channel.Architecture != "" && channel.Architecture != architecture) ||
		(channel.PackageArch != "" && channel.PackageArch != packageArch) ||
		channel.System == nil || channel.Packages == nil || !channel.System.Verified || !channel.Packages.Verified ||
		!fingerprintPattern.MatchString(channel.System.Fingerprint) ||
		!fingerprintPattern.MatchString(channel.Packages.Fingerprint) ||
		channel.Packages.SystemFingerprint != channel.System.Fingerprint ||
		channel.System.FreeBSDPinID != channel.Packages.FreeBSDPinID {
		return invalid
	}
	return validatePackageBinding(channel, channel.Packages)
}

// preReleaseChannels are the channels published next to Stable and devel, with
// the label each one carries.
var preReleaseChannels = map[string]string{
	TestingChannel:   "Testing",
	CandidateChannel: "Release Candidate",
}

// validateRetainedPreRelease checks a pre-release channel carried alongside
// devel: a complete pair for this architecture that is never the default.
func validateRetainedPreRelease(channel Channel, name, label, architecture, packageArch, abi, altABI string) error {
	invalid := fmt.Errorf("invalid retained %s channel", label)
	if channel.Name != name || channel.Default ||
		channel.Description != "FreeSense "+channel.PackageTrain+" "+label {
		return invalid
	}
	channel.Name = "stable"
	if err := validateRetainedStable(channel, architecture, packageArch, abi, altABI); err != nil {
		return invalid
	}
	return nil
}

// PreserveStable carries the Stable and pre-release channels of an existing signed
// manifest into next, so signing a new Development pair never removes a
// published release, the Testing line or a release candidate. An existing manifest without them
// leaves next unchanged; one that fails verification is an error rather than
// something to ignore.
func PreserveStable(next Payload, existing []byte, key *rsa.PublicKey) (Payload, error) {
	old, err := ParseSigned(existing, key)
	if err != nil {
		return Payload{}, fmt.Errorf("verify existing manifest: %w", err)
	}
	channels := make(map[string]Channel, len(next.Channels)+3)
	for name, channel := range next.Channels {
		channels[name] = channel
	}
	for name := range preReleaseChannels {
		if channel, ok := old.Channels[name]; ok {
			channels[name] = channel
		}
	}
	if stable, ok := old.Channels["stable"]; ok {
		channels["stable"] = stable
		if devel, ok := channels["devel"]; ok {
			devel.Default = !stable.Default
			channels["devel"] = devel
		}
	}
	next.Channels = channels
	return next, nil
}

// keepRetained refuses a Development manifest replacement that would remove or
// change a pre-release channel. The replacement was signed earlier in the run;
// if one was published meanwhile, the signed copy is stale and must not
// roll it back.
func keepRetained(old, next Payload) error {
	if err := keepStable(old, next); err != nil {
		return err
	}
	for name, label := range preReleaseChannels {
		before, ok := old.Channels[name]
		if !ok {
			continue
		}
		after, ok := next.Channels[name]
		if !ok {
			return fmt.Errorf("publication would drop the %s channel", label)
		}
		if before.Version != after.Version || before.Description != after.Description ||
			before.Default != after.Default ||
			!componentIdentityEqual(before.System, after.System) ||
			!componentIdentityEqual(before.Packages, after.Packages) {
			return fmt.Errorf("the %s channel changed after this manifest was signed", label)
		}
	}
	return nil
}

// keepStable refuses a manifest replacement that would remove the published
// Stable channel, rewrite its identity, or move it backwards.
func keepStable(old, next Payload) error {
	oldStable, ok := old.Channels["stable"]
	if !ok {
		return nil
	}
	newStable, ok := next.Channels["stable"]
	if !ok {
		return errors.New("publication would drop the Stable channel")
	}
	if oldStable.Version == newStable.Version {
		if !componentIdentityEqual(oldStable.System, newStable.System) ||
			!componentIdentityEqual(oldStable.Packages, newStable.Packages) {
			return errors.New("an immutable stable version cannot be rewritten")
		}
		return nil
	}
	if !stableAdvances(oldStable.Version, newStable.Version) {
		return errors.New("publication would move the Stable channel backwards")
	}
	return nil
}

func Promote(payload Payload, component string, now time.Time, soak time.Duration) (Payload, error) {
	return Payload{}, errors.New("component promotion is disabled; publish a checked immutable Stable pair")
}

func channelMetadataMatches(channel Channel, options UpdateOptions) bool {
	return channel.Name == "devel" &&
		channel.Description == "Development version" &&
		channel.Version == options.Version &&
		channel.PackageTrain == options.PackageTrain &&
		channel.ABI == options.ABI &&
		channel.AltABI == options.AltABI &&
		(channel.Architecture == "" || channel.Architecture == options.Architecture) &&
		(channel.PackageArch == "" || channel.PackageArch == options.PackageArch) &&
		channel.Default
}

// stableAdvances reports whether next is a strictly newer release than current.
// A Stable pointer moves forward only, but it may cross into a newer train
// (1.0.7 -> 1.1.0): installed systems upgrade one way and never go back.
func stableAdvances(current, next string) bool {
	currentMatch := releaseVersionPattern.FindStringSubmatch(current)
	nextMatch := releaseVersionPattern.FindStringSubmatch(next)
	if len(currentMatch) != 4 || len(nextMatch) != 4 {
		return false
	}
	for index := 1; index <= 3; index++ {
		var currentPart, nextPart int
		if _, err := fmt.Sscanf(currentMatch[index], "%d", &currentPart); err != nil {
			return false
		}
		if _, err := fmt.Sscanf(nextMatch[index], "%d", &nextPart); err != nil {
			return false
		}
		if nextPart != currentPart {
			return nextPart > currentPart
		}
	}
	return false
}

func componentIdentityMatches(component *Component, fingerprint, systemFingerprint, freeBSDPinID,
	builtAgainstSystem string, osVersion uint64, artifactURL string, generation uint64) bool {
	return component != nil &&
		component.Fingerprint == fingerprint &&
		component.SystemFingerprint == systemFingerprint &&
		component.FreeBSDPinID == freeBSDPinID &&
		component.BuiltAgainstSystem == builtAgainstSystem &&
		component.OSVersion == osVersion &&
		component.URL == artifactURL &&
		component.Generation == generation
}

func componentIdentityEqual(left, right *Component) bool {
	return left != nil && right != nil &&
		componentIdentityMatches(left, right.Fingerprint, right.SystemFingerprint, right.FreeBSDPinID,
			right.BuiltAgainstSystem, right.OSVersion, right.URL, right.Generation)
}

func validatePackageBinding(channel Channel, packages *Component) error {
	if packages == nil || !fingerprintPattern.MatchString(packages.SystemFingerprint) ||
		!fingerprintPattern.MatchString(packages.BuiltAgainstSystem) ||
		!fingerprintPattern.MatchString(packages.FreeBSDPinID) {
		return errors.New("packages component has no valid compatibility binding")
	}
	if channel.System == nil || channel.System.Fingerprint != packages.SystemFingerprint {
		return errors.New("packages component is not bound to the channel system")
	}
	if channel.System.FreeBSDPinID != packages.FreeBSDPinID {
		return errors.New("packages component is not bound to the channel FreeBSD pin")
	}
	return nil
}

func componentOf(channel *Channel, component string) (*Component, error) {
	switch component {
	case "system":
		return channel.System, nil
	case "packages":
		return channel.Packages, nil
	default:
		return nil, errors.New("component must be system or packages")
	}
}
