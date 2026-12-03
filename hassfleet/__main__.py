"""Run the controller and reconcile pending Swarm actions."""

import argparse
import asyncio
import logging
from pathlib import Path

from aiohttp import web

from .catalog import Catalog, Repository, fetch_repository
from .config import load_config
from .controller import Controller
from .emqx import EMQX_SLUG
from .ingress import Ingress
from .supervisor import create_app
from .swarm import SwarmRuntime


async def _reconcile(controller, stopping):
    while not stopping.is_set():
        await asyncio.to_thread(controller.reconcile)
        try:
            await asyncio.wait_for(stopping.wait(), timeout=5)
        except TimeoutError:
            pass


def main():
    parser = argparse.ArgumentParser(
        description="Run the HassFleet native app controller"
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--fetch", action="store_true", help="Fetch the configured repository snapshots"
    )
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        repositories = tuple(Repository(**repo) for repo in config.repositories)
        if args.fetch:
            for repo in repositories:
                fetch_repository(repo)
            return
        catalog = Catalog(repositories)
        emqx_token = config.emqx_token()
        runtime = SwarmRuntime(
            **config.swarm,
            emqx_slug=EMQX_SLUG if emqx_token else None,
            emqx_token=emqx_token,
        )
        with Controller(
            catalog,
            runtime,
            config.state,
            arch=config.arch,
            admissions=config.admissions,
            emqx_lab=config.emqx_lab,
        ) as controller:

            async def emqx_info():
                try:
                    return await asyncio.to_thread(controller.info, EMQX_SLUG)
                except (KeyError, RuntimeError):
                    return {}

            async def emqx_started():
                record = await emqx_info()
                return record.get("emqx_lab", False) and record["state"] == "started"

            async def emqx_panel():
                return (await emqx_info()).get("ingress_panel", False)

            ingress = None
            if settings := config.emqx_ingress:
                ingress = Ingress(
                    slug=EMQX_SLUG,
                    backend_url=settings.backend_url,
                    core_socket=settings.core_socket,
                    core_peer=settings.core_peer,
                    app_status=emqx_started,
                    panel_enabled=emqx_panel,
                )
            app = create_app(
                controller,
                config.token(),
                arch=config.arch,
                core_version=config.core_version,
                ingress=ingress,
            )

            async def reconcile_context(_app):
                stopping = asyncio.Event()
                task = asyncio.create_task(_reconcile(controller, stopping))
                try:
                    yield
                finally:
                    stopping.set()
                    await task

            app.cleanup_ctx.append(reconcile_context)
            web.run_app(app, host=config.host, port=config.port, access_log=None)
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        parser.exit(2, f"HassFleet startup failed: {exc}\n")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
