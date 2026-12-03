"""Verify the pinned Matter Hub app repository through HassFleet's catalog."""

from pathlib import Path
from tempfile import TemporaryDirectory

from hassfleet.catalog import Catalog, Repository, fetch_repository
from hassfleet.controller import Controller

REPOSITORY = "https://github.com/RiDDiX/home-assistant-addons"
REVISION = "287e0f0f866963a74a0ee465aa223cae5d26f37b"
MANIFEST = "ca732befdf321f11f112b5f564b7010874ff5423aed250fddc2f35a330c1e755"
IMAGE = (
    "ghcr.io/riddix/home-assistant-matter-hub-addon"
    "@sha256:b274b3258cc9ba84def87751fce405830b94c1025e7c3b1672d011785a81ffca"
)
APP = "riddix_hamh"
VERSION = "2.1.0"


def main():
    with TemporaryDirectory(prefix="hassfleet-matter-catalog-") as directory:
        root = Path(directory)
        repo = Repository("riddix", REPOSITORY, REVISION, root / "snapshot")
        fetch_repository(repo)
        catalog = Catalog([repo])
        slugs = {app.slug for app in catalog.releases()}
        if slugs != {APP, APP + "-alpha", APP + "-testing"}:
            raise RuntimeError("Unexpected Matter Hub release channels")
        release = catalog.get(APP)
        if release.version != VERSION or release.manifest_sha256 != MANIFEST:
            raise RuntimeError("Stable Matter Hub manifest changed")
        if release.image != IMAGE.split("@", 1)[0]:
            raise RuntimeError("Unexpected Matter Hub image repository")
        if not {
            "host_network",
            "homeassistant_api",
            "ingress",
            "ingress_port",
            "map",
        } <= set(release.unsupported):
            raise RuntimeError("Catalog did not report the Matter Hub capability gaps")
        # A runtime with no methods records a strict no-write boundary. The
        # public controller entry point must reject the app before using it.
        with Controller(
            catalog,
            object(),
            root / "state.sqlite",
            arch="amd64",
            admissions={APP: {VERSION: IMAGE}},
        ) as controller:
            admitted = next(app for app in controller.catalog() if app.slug == APP)
            expected_reasons = (
                *release.unsupported,
                "App runtime options are outside the admitted Phase 1 profile",
            )
            if admitted.unsupported != expected_reasons:
                raise RuntimeError(
                    f"Unexpected capability denial: {admitted.unsupported}"
                )
            try:
                controller.install(APP)
            except ValueError as error:
                if str(error) != ". ".join(expected_reasons):
                    raise RuntimeError(
                        "Install failed for an unexpected reason"
                    ) from error
                if controller.installed():
                    raise RuntimeError(
                        "Rejected Matter Hub app created installed state"
                    ) from None
            else:
                raise RuntimeError(
                    "Image pin alone granted Matter Hub runtime capabilities"
                )
        print("PASS pinned Matter Hub stable, alpha and testing manifests loaded")
        print(
            "PASS exact stable image admission still denies unsupported runtime capabilities"
        )


if __name__ == "__main__":
    main()
