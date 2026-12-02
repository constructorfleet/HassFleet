# Live worker bearer and stock Core cookie results

Run on December 2, 2026 (America/Denver) with two nested Linux ARM64 Docker Engine 29.0.4 daemons in Docker Desktop. Pinned Core 2026.11.3 ran on the manager. Pinned File editor 6.3.1 and the echo fixture ran on the worker. All credentials were generated for this run.

The runner exited 0. The options checks observed 401 for no bearer and 403 for a supplied unknown, retired or revoked bearer. Replacing the token snapshot left the old app task alive long enough to prove denial. Replacing its task subsequently proved successful admission with the new bearer. The removal test again held the current app task alive and verified the sibling role still worked.

```text
PASS live File editor worker bearer reads own options; missing, unknown, cross-app and manager access denied
PASS old bearer receives HTTP 403 from the same still-running File editor worker task after rotation
PASS replacement task accepts only the current bearer while retired bearer remains denied
PASS stock Core denies restricted session to a standard user
PASS stock Core serves the pinned File editor CSS and JS bytes to owner only
PASS stock Core forwards authenticated text and binary WebSocket frames across Swarm
PASS cookieless WebSocket yields no app frames and closes (ERROR)
PASS Core user deletion revokes an otherwise unexpired ingress cookie
PASS expired owner cookie denied and freshly issued owner cookie accepted
PASS revocation denies the current running File editor task without affecting the sibling echo identity
```

Stock Core forwarded two allowlisted File editor assets, and the test matched their SHA-256 digests against files inside the pinned image. The gateway did not serve File editor HTML. Session checks covered later requests following expiry and a real account removal. The already-established echo WebSocket had closed before account deletion.

Cleanup found zero remaining Desktop containers and networks bearing the lab label.
