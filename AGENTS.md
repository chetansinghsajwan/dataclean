# AGENTS.md

## 1. Project Context & Environment

- **Environment:** Run all commands inside the Nix dev shell from `flake.nix`
  (`nix develop`, or direnv via `.envrc`). Do not run commands on the local host
  outside it. Machine-local variables and secrets go in the git-ignored
  `.envrc.local` (see `.envrc.sample`).
- **Git hooks:** hk, configured in `.config/hk.pkl`. Hooks call Taskfile tasks.
- **Python Package Manager:** `uv`
- **Python Version:** 3.12 managed via `uv`.
- **Primary Tooling:** Ruff (Linting & Formatting), ty (Type Checking), Pytest
  (Testing)

## 2. Project Design

- **Cleaning Architecture:** Cleaning is handled by cleaners.
- **The Base Class:** There is a single base class for all cleaners called
  `Cleaner`, defined in `core/src/dataclean/cleaners/cleaner.py`.
- **Immutability & Compilation:** The cleaner is always frozen and follows the
  design that configuration is provided during cleaner object creation. All
  prerequisite calculations and type validation are done exactly once during
  creation. During runtime (e.g., in `clean_row`), repeated code and condition
  branching overhead must be avoided as much as possible.
- **Engine Abstraction:** Data manipulation is handled by data engines.
- **The DataFrame Interface:** There is a base class for dataframes of engines
  called `DataFrame`.
- **Implementation Decoupling:** There are concrete data engine implementations
  like `PandasDataFrame` and `PysparkDataFrame`. Never depend directly on the
  underlying implementation; always manipulate data strictly using the
  `DataFrame` interface.

## 3. Tooling & Execution Commands

Always use the `Taskfile.yml` tasks inside the Nix dev shell for routine project commands
such as setup, formatting, checks, fixes, and tests. Do not call the underlying
tools directly when an equivalent Taskfile task exists.

- **Environment Setup:** `task setup` (Installs all dependencies and sets up
  the virtual environment with uv, and installs the hk git hooks).
- **Format all supported files:** `task fmt`
- **Check all supported files:** `task check`
- **Check Python dependencies:** `task check:deps` (deptry: every package's
  imports must match its own `pyproject.toml` dependencies)
- **Apply safe fixes:** `task fix`
- **Apply unsafe fixes:** `task fix:unsafe` (requires explicit user approval,
  because it may change behavior).
- **Run all tests:** `task test`
- **Run core tests with coverage:** `task test:cov`
- **Run cleaner or engine tests:** `task test:cleaners`, or an engine task
  such as `task test:pandas`, `task test:pyspark` or `task test:ibis`
- **Run a targeted test task:** use the named tasks such as `task test:phone`,
  `task test:email`, `task test:country`, `task test:pandas`, or
  `task test:pyspark`.
- **Add Dependency:** `uv add <package_name>`
- **Add Dev Dependency:** `uv add --dev <package_name>`

### Task subcommands and file targeting

Use the language-specific Taskfile commands below. For commands that accept
paths, pass them after `--` with whitespace separation, for example
`task fmt:py -- filepath.py filepath2.py`—never comma-separate paths.

| Files                            | Format          | Check             | Safe fix        | Standard input        |
| -------------------------------- | --------------- | ----------------- | --------------- | --------------------- |
| YAML                             | `task fmt:yaml` | `task check:yaml` | `task fix:yaml` | `task fmt:yaml:stdio` |
| TOML                             | `task fmt:toml` | `task check:toml` | `task fix:toml` | `task fmt:toml:stdio` |
| Markdown                         | `task fmt:md`   | `task check:md`   | `task fix:md`   | `task fmt:md:stdio`   |
| Shell/Bash                       | `task fmt:sh`   | `task check:sh`   | `task fix:sh`   | `task fmt:sh:stdio`   |
| JSON/JSONC                       | `task fmt:json` | `task check:json` | `task fix:json` | `task fmt:json:stdio` |
| Python (`.py`, `.pyi`, `.ipynb`) | `task fmt:py`   | `task check:py`   | `task fix:py`   | `task fmt:py:stdio`   |
| Nix                              | `task fmt:nix`  | `task check:nix`  | `task fix:nix`  | `task fmt:nix:stdio`  |
| GitHub Actions                   | —               | `task check:gha`  | —               | —                     |

- All format, check, and fix tasks other than TOML accept specific paths after
  `--`; their default target is the repository root. `task fmt:toml`,
  `task check:toml`, and `task fix:toml` operate on the project’s TOML files.
- `task fix:py:unsafe` applies Python unsafe fixes and prompts because they can
  change behavior; obtain explicit user approval before using it.
- There is no generic `task fmt:stdio`; stdin tasks are language-specific, as
  listed above.

Safe, in-scope commands—including reading files, formatting, linting, and
testing—do not require asking the user for permission. Ask only before commands
that are destructive, need elevated access, or create a meaningful external
side effect.

## 4. Strict Guardrails & Code Conventions

### Typing & Guardrails (Non-Negotiable)

- **Strict Typing:** Every function signature MUST include explicit type hints
  for all parameters and return values (e.g.,
  `def get_user(user_id: int) -> User | None:`).
- **No Any:** Do not use `Any` types. If a type is genuinely dynamic, utilize
  structural subtyping via `Protocol`, generic type variables (`TypeVar`), or a
  clean `Union`.
- **Validation:** Always execute the type check (`task check:py`, which runs
  Ruff and `ty`) before marking a feature or file change as complete. Zero
  type errors are permitted.

### Code Quality & Refactoring

- **Ruff Compliance:** Ensure all code adheres to the rules defined in
  `pyproject.toml`. Let `ruff check --fix` handle auto-fixable errors before
  writing code manually.
- **Test Invariants:** All new logic must be accompanied by matching unit or integration tests in
  the package's `tests` directory (`core/tests`, `cli/tests`, `plugins/*/tests`). Mock external API
  calls strictly using `pytest-mock`.
- **State & Scope:** Prefer pure functions and immutable data structures (like
  Pydantic v2 models or frozen dataclasses) to minimize side effects.

### Local Guardrails

- **File System:** Do not modify `flake.nix` / `flake.lock` unless explicitly
  instructed.
- **Lockfiles:** Never manually edit `uv.lock`. Always let `uv` handle lockfile
  updates through standard CLI commands.

## 5. Local Agent Context

- **Local-only context:** If the `.agents-local/` directory exists in the
  repository root, read the files in it before starting work and follow them.
  The directory is git-ignored and holds private, project-specific notes for
  this machine only. Never commit it, and never copy its contents into tracked
  files.
