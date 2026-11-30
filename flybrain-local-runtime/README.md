# FlyBrain Local Runtime (Android / Termux)

This directory defines the integration boundary for the local FlyBrain runtime on Android without root access.

## Status

This is an integration scaffold, not a copy of the private/local runtime currently on the user's phone. The original `worker_v04.py`, `core.py`, local database, and token file have not been recovered from this repository. Do not substitute the cloud `worker/flybrain_worker.py` from FlyBrain-Research-Platform: it uses a different Supabase execution contract.

## Intended architecture

- **Local queue:** SQLite database owned by the Termux project.
- **Local worker:** the verified local Worker v0.4 implementation, once its exact source is available.
- **Local bridge:** loopback-only HTTP API with bearer authentication.
- **Browser adapter:** Chromium CDP bound to `127.0.0.1` only.
- **Security agent:** policy-enforced coordinator for explicitly authorized, non-destructive network-auth diagnostics.

## Non-negotiable boundaries

1. Bind Bridge and CDP to loopback only; never expose either service to LAN or the public internet.
2. Do not store tokens, passwords, cookies, subscriber credentials, or private network data in Git.
3. Do not run the legacy unleased recovery command against a database shared with Worker v0.4.
4. Do not run Worker v0.3 and v0.4 concurrently against the same SQLite database.
5. No brute force, authentication bypass, subscriber-data extraction, denial-of-service, configuration changes, or production-impacting tests.
6. Browser automation must start with `about:blank` or an explicitly allowlisted test URL.
7. Treat all local changes as staging until backed up and independently verified.

## Current next step

Recover the exact local runtime source from a user-provided project archive or an identified private repository. Then add it to this branch only after secrets are excluded and the source provenance is confirmed. Run tests against a disposable SQLite database before changing any device-side files.
