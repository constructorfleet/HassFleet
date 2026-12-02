# Phase 0 image admission

**G8 remains NO-GO for production.** On December 2, 2026, the three current stable upstream releases still resolved to the Phase 0 images. All three OCI indexes passed publisher signature verification, with six matching platform provenance subjects. Both platforms of all three images still have unresolved scanner findings. The pinned File editor also crosses an app credential boundary in its default web UI. No admission exception was exercised or approved.

## Released artifacts and platform pins

GitHub's release API and GHCR were checked at 01:30 Mountain Time on December 2, 2026. The Docker registry's `stable` Core tag resolved to the same Core index.

| Product and GHCR repository | Latest published stable release | Release commit | OCI index |
| --- | --- | --- | --- |
| Core `home-assistant/home-assistant` | [2026.11.3](https://github.com/home-assistant/core/releases/tag/2026.11.3) | `92da9f154079459b9e547126f9bd9fce726de16a` | `sha256:24e541ddae5818bf8eb27898b9ba00d0c344a655aa5097e9e9bd4b19356be847` |
| Mosquitto `home-assistant/app-mosquitto` | [7.1.3](https://github.com/home-assistant/app-mosquitto/releases/tag/7.1.3) | `d08790bb7a9f6b0d477f8ec39df9a87f396dfe67` | `sha256:f126117ec9499f6b872f746255d68a7b44398ac1181dae47cc5ef39d2ffefcc1` |
| File editor `home-assistant/app-configurator` | [6.3.1](https://github.com/home-assistant/app-configurator/releases/tag/6.3.1) | `c4e65fcb0b2c7e21dcd5c730092bdb6a50991b37` | `sha256:95003ec498bf6060e9bfcbd1ad71da67051fdd2088e163abceae687419702f95` |

The existing six raw scan records were reused after independently resolving each index and child manifest. In all six cases the scanner's index, Linux architecture and image config ID matched the registry record. All digests below use SHA-256.

| Product | Platform | Platform manifest | Config digest |
| --- | --- | --- | --- |
| Core | linux/amd64 | `fbbd521bd989893b6c350877d17e1eb1126b6a1bfb715c28e6945f1c82ae0093` | `313029fcb3acece69f9f3294eb1344c8e1ade8ab93d3b42b03e368994da1b587` |
| Core | linux/arm64 | `ee500645d61b5483d0b05eebd4f2de22c390618ec178df0e1114a77d40d6d650` | `b290c141df8aa885e896c6d51be36030796a4c78cc508402480aa5ac8a2625d1` |
| Mosquitto | linux/amd64 | `14c17f198c1be7d5632f003fbcb48b546f8ebadba4a3ac26d5119a266bad0d0a` | `64453fab240dc72397068fa520304f4783e742c6cdd99b92f8742191d30f6201` |
| Mosquitto | linux/arm64 | `342d0aff333c14c4624e406ccfca958e6051c63da370a617c0bf41d868fc0ca3` | `42a5afb7761becd28dc73f758a61a063e555188a0c86c5442dfc00f0fb53ff1e` |
| File editor | linux/amd64 | `530a6f5d01eaef0a6811287f2fde1340e4f4e76e8b8934ed943ff253d0e67a69` | `33dd1e6df0b31ed212996d0b1bd79df917018f2650bc6815a0ac391e62b32f39` |
| File editor | linux/arm64 | `2c2724c01195250b2c13452c92effd8b50e182b5498c600026b1236a3cbb1f9e` | `cbe940b31cec4d2b253b667b20e8c4521ab40799049e797779f692c1b1046e8b` |

Core `2026.12.0b5` resolved to `sha256:41a3901767f2bbd8f05b6c4501cc29ad8a3ab643b4ecfa50a424baa50a49bd2b` but GitHub marked it as a prerelease. Its OCI index provided provenance without a package inventory, so a package-fix comparison was unavailable from attached metadata. The app development branches bumped their Home Assistant base images after the stable releases. A base-tag change does not establish which packaged vulnerabilities clear or that the application credential boundary has changed. The checked stable releases offered no replacement digest to approve. [Core prerelease](https://github.com/home-assistant/core/releases/tag/2026.12.0b5) · [Mosquitto development base change](https://github.com/home-assistant/app-mosquitto/commit/21f1656f490f4db743845de8d3179371d58b5666) · [File editor development base change](https://github.com/home-assistant/app-configurator/commit/bcfa94401e8ca5b057518983586e4351fe95b667)

## Verification and trust boundaries

Cosign `v3.1.6` verified all three digest-qualified indexes with the default public Sigstore trust material. The checks validated the signed digest claims, Fulcio chains and transparency log inclusion using the bundled proof. The certificate issuer was GitHub Actions OIDC at `https://token.actions.githubusercontent.com`. The certificate also had to match the exact workflow subject, calling repository, release tag and commit listed above. The public Cosign release asset was checked against its GitHub release SHA-256 before execution. [Sigstore verification](https://docs.sigstore.dev/cosign/verifying/verify/) · [Cosign release](https://github.com/sigstore/cosign/releases/tag/v3.1.6)

| Signed index | Required certificate workflow identity | Required calling repository | Matched signatures |
| --- | --- | --- | ---: |
| Core | `https://github.com/home-assistant/core/.github/workflows/builder.yml@refs/tags/2026.11.3` | `home-assistant/core` | 6 |
| Mosquitto | `https://github.com/home-assistant/workflows/.github/workflows/app-deploy.yaml@43290e4d60baf0ff53555e1766aa0d4ec5cb3a89` | `home-assistant/app-mosquitto` | 1 |
| File editor | `https://github.com/home-assistant/workflows/.github/workflows/app-deploy.yaml@43290e4d60baf0ff53555e1766aa0d4ec5cb3a89` | `home-assistant/app-configurator` | 1 |

The shared app workflow requires checking the calling repository because both app signatures use the same reusable workflow identity. A negative verification with the wrong File editor source SHA returned a certificate identity mismatch. Reproduce verification with the values above.

```sh
cosign verify \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity "$workflow_identity" \
  --certificate-github-workflow-repository "$calling_repository" \
  --certificate-github-workflow-ref "refs/tags/$release_tag" \
  --certificate-github-workflow-sha "$release_commit" \
  "$ghcr_repository@$index_digest"
```

The signed index binds the platform and attestation descriptors by digest. Registry bytes verified all six BuildKit attestation manifests and their in-toto statements against their parent SHA-256 descriptors. Every `https://slsa.dev/provenance/v1` statement named the expected child manifest as its subject. The builder claims point to the official workflow runs below. The reviewed attachment set contained only provenance, and GitHub's artifact-attestation lookup returned 404 for each index. Publisher authentication here rests on the verified Cosign index signature and the digest chain. Separate attestation signatures, reproduction of the build, independent base-image trust claims and a complete signed SBOM were outside these checks. [BuildKit storage format](https://docs.docker.com/build/metadata/attestations/attestation-storage/) · [Core build](https://github.com/home-assistant/core/actions/runs/45263203366/attempts/1) · [Mosquitto build](https://github.com/home-assistant/app-mosquitto/actions/runs/40517329248/attempts/1) · [File editor build](https://github.com/home-assistant/app-configurator/actions/runs/42783760617/attempts/1) · [App signing policy](https://github.com/home-assistant/workflows/blob/43290e4d60baf0ff53555e1766aa0d4ec5cb3a89/.github/workflows/app-deploy.yaml#L203-L235)

## Vulnerability evidence

The reused Trivy 0.77.0 scan records were generated at 06:54–06:58 UTC on December 2, which was still December 1 in Mountain Time. The paired logs reported a fresh database download from the Trivy mirror. The database digest was unavailable in those logs. The reported finding sets matched across the two architectures for each product under the same identity key as the [test strategy](../testing.md), comprising vulnerability ID, package, severity and fixed version.

| Product | OS inventory | Critical per platform | High per platform | Rows without a reported fix per platform |
| --- | --- | ---: | ---: | --- |
| Core | Alpine 3.24.3 | 5 | 73 | 1 Critical, 1 High |
| Mosquitto | Debian 13.7 | 10 | 169 | 61 High |
| File editor | Alpine 3.24.4 | 0 | 56 | 0 |

Mosquitto has 190 raw High matches per architecture. The 169-row count collapses duplicate match identities across result targets. A fix in the report means a vendor fix exists. The installed image still carries the reported version. The output covers recognized OS packages and selected Python, Go and Rust artifacts. The Core scanner emitted a warning about third-party SBOM data, and the Mosquitto scan identified Go findings in `pw` and `tempio` without separate inventory for the broker's compiled authentication plug-in. The extent of runtime reachability, bundled frontend coverage, manually built binaries and dependencies outside scanner inventory requires separate evidence. [Trivy vulnerability coverage and severity selection](https://trivy.dev/docs/latest/scanner/vulnerability/) · [Mosquitto build](https://github.com/home-assistant/app-mosquitto/blob/d08790bb7a9f6b0d477f8ec39df9a87f396dfe67/mosquitto/Dockerfile#L28-L53)

### Core

- **Alpine OpenSSH packaging.** Three Critical matches were the same `CVE-2026-123158` against `openssh-client-common`, `openssh-client-default` and `openssh-keygen` at `10.3_p1-r1`. The Alpine 3.24 backport is `10.3_p1-r2`. The advisory describes an affected `sshd` configuration, and neither scanned Core OS package inventory listed an SSH server package. Treat these as stale package rows, with no demonstrated SSH daemon exposure from them. Home Assistant's Core image release must carry the rebuilt base packages for the pin to change. File editor's separate Alpine image already carried `10.3_p1-r2` for the same client packages. [Alpine advisory](https://www.alpinelinux.org/posts/2026-11-05-openssh-password-authentication-bypass/) · [Core base-selection workflow](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/.github/workflows/builder.yml#L199-L214)
- **Python dependencies.** Critical `CVE-2026-96760` matched Authlib `1.7.2`. The maintainer advisory lists `1.9.0` as the fix. Critical `CVE-2026-85394` matched `python-jose` `3.5.0`, still its latest upstream release, with an open issue and no fixed release observed. The corresponding High row without a reported fix was `ecdsa` `0.19.2`, `CVE-2024-23342`. The package scans establish installed versions. Whether the intended HA configuration reaches affected methods remains unverified. Home Assistant's Core maintainers own the packaged dependency resolution and any replacement or backport evidence for the Core release. [Authlib advisory](https://github.com/authlib/authlib/security/advisories/GHSA-6v38-4h7w-rj9h) · [python-jose release](https://github.com/mpdavis/python-jose/releases/tag/3.5.0) · [python-jose upstream issue](https://github.com/mpdavis/python-jose/issues/414) · [ecdsa advisory](https://github.com/tlsfuzzer/python-ecdsa/security/advisories/GHSA-wj6h-64fc-37mp)

**Authlib dependency trace.** The exact Core image installs the aggregate integration requirements and contains Authlib `1.7.2`. A source scan found zero direct `authlib` imports in the bundled Home Assistant Python package. Installed distribution metadata and manifests tie Authlib to `pydiscovergy 3.0.2` (inexogy), `pysenz 1.1.2` (SENZ), and `PyViCare 2.63.0` (Viessmann ViCare). Home Connect's `aiohomeconnect 0.39.1` declares it only for the `cli` extra. The inspected clients import OAuth helpers and had zero direct references to the JSON-signature API in the advisory. This narrows the finding to an installed integration dependency with unproven exposure in the target configuration. Authlib `1.9.0` is the upstream fix and falls outside the pinned SENZ client's `<1.8.0` constraint. The trace inspected image metadata and source without enabling integrations or exercising the advisory. [Core image build](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/Dockerfile#L42-L49) · [inexogy manifest](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/discovergy/manifest.json) · [SENZ manifest](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/senz/manifest.json) · [ViCare manifest](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/vicare/manifest.json) · [Home Connect manifest](https://github.com/home-assistant/core/blob/92da9f154079459b9e547126f9bd9fce726de16a/homeassistant/components/home_connect/manifest.json) · [Authlib advisory](https://github.com/authlib/authlib/security/advisories/GHSA-6v38-4h7w-rj9h).

### Mosquitto

- **Debian packages.** Four Critical nginx CVEs accounted for eight rows across `nginx` and `nginx-common`. Debian identifies installed `1.26.3-3+deb13u10` as vulnerable and fixed security package `1.26.3-3+deb13u11`. Critical Brotli `CVE-2026-111497` matched `libbrotli1` `1.1.0-2+b7`, with a Debian fix in `1.1.0-2+deb13u1`. The stock app's nginx template is a loopback-only HTTP auth service with no default HTTP/2, HTTP/3 or mail service enabled. This narrows the default listener's exposure to those findings. It supplies no general proof about the linked library's reachability or the unreviewed High rows. The official app build resolves nginx from Debian and controls which package revision ships. [Debian nginx advisory](https://security-tracker.debian.org/tracker/DSA-6642-1) · [Debian Brotli tracker](https://security-tracker.debian.org/tracker/CVE-2026-111497) · [Mosquitto app Dockerfile](https://github.com/home-assistant/app-mosquitto/blob/d08790bb7a9f6b0d477f8ec39df9a87f396dfe67/mosquitto/Dockerfile#L1-L26) · [nginx template](https://github.com/home-assistant/app-mosquitto/blob/d08790bb7a9f6b0d477f8ec39df9a87f396dfe67/mosquitto/rootfs/usr/share/tempio/nginx.gtpl#L21-L39)
- **Compiled Go helper.** Critical `CVE-2025-68121` matched the Go `v1.24.4` standard library in `/usr/local/bin/pw`. The Go advisory lists fixed maintained versions and a TLS session resumption condition. The stock startup script calls `pw` as a local password hashing helper. That call site does not establish a TLS session path. The app build compiles the helper with its selected Go toolchain, so any replacement image needs an auditable toolchain change and separate coverage for its shared authentication plug-in. [Go advisory](https://pkg.go.dev/vuln/GO-2026-4337) · [Helper build](https://github.com/home-assistant/app-mosquitto/blob/d08790bb7a9f6b0d477f8ec39df9a87f396dfe67/mosquitto/Dockerfile#L41-L53) · [App startup use](https://github.com/home-assistant/app-mosquitto/blob/d08790bb7a9f6b0d477f8ec39df9a87f396dfe67/mosquitto/rootfs/etc/cont-init.d/mosquitto.sh#L41-L57)

### File editor

- **Alpine and inherited Go tooling.** The 56 High rows split into 33 OS package matches and 23 in `/usr/bin/tempio`. Examples include the Alpine `libxml2` package at `2.13.9-r2` and a compiled Go tool at `v1.26.5`. Alpine's v3.24 security database confirms fixes for the six `libxml2` rows in `2.13.9-r3` and `2.13.9-r4`. Trivy reported a fix for all 56 rows. The app uses a digest-pinned Home Assistant Alpine base and separately installs the Python editor. The base-image release and any helper rebuild must be reflected in a released File editor digest before package fixes count for this deployment. No runtime reachability decision was made for the full set. [Pinned Dockerfile](https://github.com/home-assistant/app-configurator/blob/c4e65fcb0b2c7e21dcd5c730092bdb6a50991b37/configurator/Dockerfile#L1-L24) · [Alpine package security database](https://secdb.alpinelinux.org/v3.24/main.json)
- **App credential handling.** The pinned startup passes the app's own Supervisor credential into the bundled configurator. The pinned dependency puts that setting into browser-rendered HTML. Masked display does not keep the credential on the server, and ingress authentication alone does not change where the value goes. This is a source-level admission blocker distinct from package scanner findings. It concerns the app token and its granted actions. No evidence established disclosure of a Core or system credential. The relevant ingress probe can continue within its documented fixture, with the credential-bearing route denied in that probe. The full app UI still awaits admission. [Pinned startup](https://github.com/home-assistant/app-configurator/blob/c4e65fcb0b2c7e21dcd5c730092bdb6a50991b37/configurator/rootfs/etc/s6-overlay/s6-rc.d/configurator/run#L31-L39) · [Pinned setting propagation](https://github.com/danielperna84/hass-configurator/blob/dbc81a2219b1ee4884c1c05714a438aa4375827b/hass_configurator/configurator.py#L895-L916) · [Pinned template](https://github.com/danielperna84/hass-configurator/blob/dbc81a2219b1ee4884c1c05714a438aa4375827b/hass_configurator/dev.html#L662-L675)

## Reopening G8

For an upstream replacement, lock the released source, index and both child digests. Verify the expected publisher claims again, then rescan both child images against a dated database and review unresolved High and Critical matches with their vendor and runtime context. Require an approved ingress app build that keeps app credentials server-side and rerun the native tests on the admitted combination. Record any policy exceptions with the specific digest, evidence and owner approval. The current images remain reproducible lab fixtures. The [Phase 1 lab decision](../adr/0002-open-phase-one-development.md) leaves production admission open.

A platform scan can be reproduced with the child digest and its platform. Record the scanner and database digests along with the report.

```sh
trivy image --platform "linux/$architecture" --image-src remote \
  --scanners vuln --severity HIGH,CRITICAL --format json \
  "$ghcr_repository@$platform_manifest"
```

| Prior raw report | Report SHA-256 |
| --- | --- |
| `trivy-core-amd64.json` | `7de2105b712d5f9e6625d2b2a608265cd9a62e324907fb721b3c6d772971f701` |
| `trivy-core.json` (arm64) | `1fd6d7c5510c7bf8823aa9e1d15fdf3d3dfd09c09ceda512d82c53eb96595735` |
| `trivy-mosquitto.json` (amd64) | `b19bc6e1e0cad4d70a02d7bf7bbfa85763f570484483ad4e080e74dfa7110082` |
| `trivy-mosquitto-arm64.json` | `284151ff06090f51ffe9e1c7ba1395eb5e246d665b773413372b22c3ee994919` |
| `trivy-file-editor-amd64.json` | `cb75710ce6688f7b9452a73f99c4dcdc84538c772be4fca4599d3d2a7536f6b0` |
| `trivy-file-editor.json` (arm64) | `49147d4cb4b876de0f97e9493d21bdd38178e14a3d5e7d3d49d34c246559f9cb` |
