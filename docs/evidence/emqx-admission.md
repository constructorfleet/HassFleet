# EMQX Community app production image admission

**NO-GO for production on `linux/amd64` and `linux/arm64`.** As checked on December 2, 2026 (America/Denver), the published Community app still ships affected trust roots in both platforms. The same digests also carry dependencies with available security fixes. The registry supplies digest-linked BuildKit provenance, and publisher signature verification for the images remains unestablished. Keep the existing lab approval scoped to the exact lab digests and isolated environment. This review assessed image contents and public metadata. It ran no workload and accessed no production infrastructure.

## Current publisher release

The current public stable release is app `v0.10.1`, published September 18, 2026, and its commit is `e0d0d4f3c65d0212347b093724d1b8a036f5578c`. The Community store at `8f6edd7051eeec606c0ae1f909a5bf3ccf1af9d1` still advertises `0.10.1` from `ghcr.io/hassio-addons/emqx`. The manifest SHA-256 is `67bc43e2519cc7b04acc1bb3a22b013ec2561f38c8f7474076f211117bb5b9be`. The release Dockerfile installs the EMQX Enterprise `6.3.1` Debian 13 tarball and NGINX `1.26.3-3+deb13u9`. The app publisher documents single-node use under the bundled Community License. [App release](https://github.com/hassio-addons/app-emqx/releases/tag/v0.10.1) · [Community store manifest](https://github.com/hassio-addons/repository/blob/8f6edd7051eeec606c0ae1f909a5bf3ccf1af9d1/emqx/config.yaml) · [Released Dockerfile](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/Dockerfile#L8-L27) · [App license notes](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/DOCS.md)

Raw GHCR bytes for `0.10.1` and `stable` matched each other and the lab index. The index, both platform manifests and configurations, and both platform filesystem layers were fetched by digest and verified by SHA-256. The platform configurations both identify the release commit and license label `MIT AND BUSL-1.1`. [Publisher GHCR package](https://github.com/hassio-addons/app-emqx/pkgs/container/emqx)

| Descriptor | SHA-256 |
| --- | --- |
| OCI index | `de30745971da9908460ca5430bfc3fe0428a3006fd9e764a8b7b2931fd47a48d` |
| `linux/amd64` | `605401c62ea02e7b26c1e65407d952266fdab18c145e2cb7f8fcadc36d088809` |
| `linux/arm64` | `4e991dc64e70ae8480e0a569caaa1b94a856548a58423a065080d5186827a075` |

## Confirmed trust-store issue

EMQX advisory `GHSA-qxwr-jcff-c3wm` lists EMQX Enterprise `6.3.0` through versions below `6.3.3` as affected by withdrawn trust roots. Its Docker image examples describe two distinct trust stores. To confirm applicability to the Community app, this review read the two stores directly from each app image's verified OCI layers, in manifest order. Both OS PEM bundles contain the advisory's `emSign ECC Root CA - G3` and `AAA Certificate Services` certificates by SHA-256 of their DER bytes. The same `emSign` DER bytes appear in both images' compiled `certifi-2.15.0/ebin/certifi.beam` literal tables. The compiled module matters because EMQX components using Hackney get their CA list from that code. The stock image's trust material remains affected independent of whether the current lab exercises outbound TLS. Production feature and network restrictions still matter to exposure. [EMQX advisory and certificate fingerprints](https://github.com/emqx/emqx/security/advisories/GHSA-qxwr-jcff-c3wm)

| File verified on both architectures | SHA-256 of stored bytes |
| --- | --- |
| `/etc/ssl/certs/ca-certificates.crt` | `714d457d580922dbf1d0be8bd35ba236a842b50b0072ae791582a19adef772a5` |
| `/opt/emqx/lib/certifi-2.15.0/ebin/certifi.beam` | `4b47511030de58d936547e867c5fe042d4e8889297a59f30c8227af5b61bbd93` |

Repeat the static check by reading all filesystem layer tar streams in manifest order and hashing DER certificates from the PEM bundle. For the second check, decompress the gzip-wrapped `.beam` file, read its `LitT` chunk using the BEAM chunk lengths and padding, and compare the decoded literals with the DER certificate from the PEM. This confirms the actual affected certificate in the compiled module as well as in the operating system bundle. The vendor also publishes a hot-patch path. A patch overlay, custom image, or standalone broker would be a separate artifact and acceptance scope. [EMQX advisory](https://github.com/emqx/emqx/security/advisories/GHSA-qxwr-jcff-c3wm)

## Vulnerability inventory

Trivy `0.77.0` fetched each exact platform directly from the public registry around `2026-12-03T04:12Z`. Both reports used DB schema 2 with `UpdatedAt` `2026-12-03T01:13:53.815589918Z`. Counts group by vulnerability ID, binary package name, severity and reported fixed version. The new snapshot reports one fewer High entry per architecture than the previous `19 Critical / 212 High` scan recorded in the lab evidence. Differences between snapshots carry no weight for reachability or admission on their own. Scanned targets were Debian 13.6 (`123` installed packages) and the `/usr/bin/tempio` Go binary. The scan does not cover the complete Erlang release or minified browser bundle as separate dependency targets. [Trivy release](https://github.com/aquasecurity/trivy/releases/tag/v0.77.0) · [Trivy detection and severity](https://trivy.dev/docs/v0.77/guide/scanner/vulnerability/) · [Previous lab scan](https://github.com/constructorfleet/HassFleet/blob/383a179/docs/phase-2/emqx.md#admission)

| Platform | Critical | High | Critical with fix reported | High with fix reported |
| --- | ---: | ---: | ---: | ---: |
| `linux/amd64` | 19 | 211 | 19 | 154 |
| `linux/arm64` | 19 | 211 | 19 | 154 |

The 19 Critical rows correspond to nine CVE IDs. Five NGINX IDs each appear against `nginx`, `nginx-common`, and `nginx-light`. The remaining rows cover `libbrotli1` and `perl-base`. Debian confirms fixed Trixie packages, including NGINX `1.26.3-3+deb13u10` for CVE-2026-97205 and `1.26.3-3+deb13u11` for CVE-2026-123633, and lists `1.26.3-3+deb13u12` as the current Trixie security build. The stock app's shipped NGINX uses cleartext HTTP/1.1 proxying, with no mail proxy, HTTP/2 or HTTP/3 listeners, asynchronous file I/O, or SSI configured. These checks narrow particular advisory paths. The numbers are inventory findings and carry no claim of exploitability. A newer image still needs per-finding triage for enabled request paths and libraries. [Debian NGINX tracker](https://security-tracker.debian.org/tracker/source-package/nginx) · [Debian CVE-2026-97205](https://security-tracker.debian.org/tracker/CVE-2026-97205) · [Debian CVE-2026-123633](https://security-tracker.debian.org/tracker/CVE-2026-123633) · [Debian Brotli tracker](https://security-tracker.debian.org/tracker/CVE-2026-111497) · [Stock NGINX config](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/rootfs/etc/nginx/nginx.conf) · [Stock app proxy config](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/rootfs/etc/nginx/includes/proxy.conf)

Use a single fresh DB snapshot for both scans, record its update timestamp, and substitute the platform child digest from the table. Future DB snapshots can yield different counts on the same image.

```sh
trivy --cache-dir ./trivy-cache image --download-db-only
trivy --cache-dir ./trivy-cache image --image-src remote \
  --platform linux/amd64 --scanners vuln --pkg-types os,library \
  --severity HIGH,CRITICAL --list-all-pkgs --skip-db-update --timeout 5m \
  --format json --output emqx-amd64.json \
  ghcr.io/hassio-addons/emqx@sha256:605401c62ea02e7b26c1e65407d952266fdab18c145e2cb7f8fcadc36d088809
jq '[.Results[].Vulnerabilities[]? | [.VulnerabilityID, .PkgName, .Severity, (.FixedVersion // "")]]
  | unique | group_by(.[2]) | map({severity: .[0][2], count: length})' emqx-amd64.json
```

## Provenance and signature

Each platform has a BuildKit in-toto SLSA v1 provenance statement in the OCI index. Both statements match the platform digest as subject and report the app source revision and public publisher `Deploy` run `35356799516/attempts/1`. The corresponding GitHub run independently reports success for that source revision and release event. GitHub marks the source commit signature verified. Provenance lists the Debian base image as a material and marks resolved dependencies incomplete. The released Dockerfile downloads the broker archive by HTTPS with no explicit archive digest check. [Publisher release commit](https://github.com/hassio-addons/app-emqx/commit/e0d0d4f3c65d0212347b093724d1b8a036f5578c) · [Publisher build run](https://github.com/hassio-addons/app-emqx/actions/runs/35356799516) · [BuildKit provenance format](https://docs.docker.com/build/metadata/attestations/slsa-provenance/) · [Broker archive download](https://github.com/hassio-addons/app-emqx/blob/e0d0d4f3c65d0212347b093724d1b8a036f5578c/emqx/Dockerfile#L22-L27)

| Platform | Provenance statement blob SHA-256 |
| --- | --- |
| `linux/amd64` | `4a422935bd336295adb422ce85d2f2954cc9c07749de23321423f7976809fbad` |
| `linux/arm64` | `e127510af4a17eaffaf254984e9d1a7265482ef4a987a979eb746ca99ce59048` |

The index embeds plain in-toto statements. Anonymous GHCR OCI referrer requests, the digest-derived fallback tag, legacy `.sig`, `.att`, and `.sbom` tags, and public GitHub artifact-attestation queries returned HTTP 404 for the index and both child digests. The registry checks included the separate distribution paths `emqx/amd64` and `emqx/aarch64`. Publisher signing and a publisher SBOM remain unverified. These results cover the public discovery methods checked. [Publisher GitHub package](https://github.com/hassio-addons/app-emqx/pkgs/container/emqx) · [Registry attestation storage](https://docs.docker.com/build/metadata/attestations/attestation-storage/) · [GitHub attestations endpoint](https://docs.github.com/en/rest/repos/attestations#list-attestations)

## Reopen conditions

EMQX released broker `6.3.3` on November 11, but the current Community app stable image is `0.10.1`, and its GHCR `edge` images identify version `6.3.2`. The publisher's open PR `#187` changes the broker to `6.3.3` and still pins NGINX `1.26.3-3+deb13u10` in the proposed Dockerfile. There is no published, in-scope Community app with the fixed broker at this check. A raw EMQX broker image lacks the published app's native manifest, startup and ingress contract. [EMQX LTS `6.3.3`](https://github.com/emqx/emqx/releases/tag/6.3.3) · [Community app pull request](https://github.com/hassio-addons/app-emqx/pull/187) · [Proposed Dockerfile](https://github.com/hassio-addons/app-emqx/blob/4da4d456e62fb7f647e33c17d5040bcbc9f406c7/emqx/Dockerfile#L8-L27) · [Community app releases](https://github.com/hassio-addons/app-emqx/releases)

Reassess a publisher-released Community app with the fixed broker and patched base packages. Pin the new store revision, index, and both children. Repeat the certificate check on the actual packaged bytes, verify available publisher signatures or record the residual trust decision against the new digests, triage remaining security findings for the admitted profile, and re-run the MQTT, storage and native dashboard acceptance tests before any production approval.
