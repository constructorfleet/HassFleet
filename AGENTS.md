# HassFleet repository instructions

1. Read the Phase 0 report and ADR before planning implementation. Start a production phase only after the Phase 0 gate passes and the owner approves it.
2. Run experiments on disposable infrastructure. Use fresh HA configuration and synthetic state. Keep production Swarm, existing HA, Ceph, Loki, Traefik and physical radios outside the lab until explicitly authorized.
3. Write observable acceptance tests before experiment code. Preserve source SHAs, image digests and sanitized results. Label static, simulated and end-to-end evidence separately.
4. Keep controller authority separate from workloads. Give each app only its admitted mounts, network access and token scopes. Treat inconclusive state or hardware ownership as a stop condition.
5. Use isolated Git worktrees, conventional commits and the repository issue register. Run the applicable formatting, lint, unit, integration, contract, end-to-end and security gates. Record skipped gates with the reason.
