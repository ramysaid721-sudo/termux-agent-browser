# Worker v0.5 one-shot CLI

The candidate worker is a library module. This directory adds an explicit CLI wrapper.

## Commands

From this directory:

```sh
python worker_cli.py show-db
python worker_cli.py run-once
python worker_cli.py --database "$HOME/flybrain/flybrain.db" show-db
python worker_cli.py --database "$HOME/flybrain/flybrain.db" run-once
```

- `show-db` prints the resolved path; it does not open or initialize the database.
- `run-once` attempts at most one pending task and exits. It does not create a persistent service.
- `--database` sets `FLYBRAIN_DB_PATH` before importing the worker.
- No command runs recovery, starts/stops runit, launches a loop, or installs dependencies.
- The worker currently supports diagnostic tasks only. It does not execute arbitrary shell, browser, network, or Moodle actions.
- Do not run this alongside another worker version against the same database.

## Tests

```sh
python -m py_compile worker_v05.py worker_cli.py test_worker_v05.py test_worker_cli.py
python -m unittest -v test_worker_v05.py test_worker_cli.py
```
