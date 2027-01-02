<!-- BEGIN shared AGENTS.md (synced from https://github.com/autonomouslogic/AGENTS.md, latest commit 2026-12-20T08:44:09Z, edit the source instead) -->
## Start here
- Read the README first. It covers what the project is, how to use it, and its policies. Don't copy README content into this file.
- Keep this file current. If a change affects anything it describes, update it in the same change. Remove stale information. Don't append corrections.
- If you change user-facing behavior, update the README in the same change.

## Design
- **[YAGNI](https://en.wikipedia.org/wiki/You_aren%27t_gonna_need_it) (You Aren't Gonna Need It).** Build only what the current task needs. Don't add speculative abstractions, config options, parameters, or extension points for later. Delete dead code instead of keeping it in case it's needed later.
- **[DRY](https://en.wikipedia.org/wiki/Don't_repeat_yourself) (Don't Repeat Yourself).** Every piece of knowledge lives in one place. Before you write a helper, look for an existing one. Extract duplicated logic, but don't merge code that only looks alike and changes for different reasons.
- **[KISS](https://en.wikipedia.org/wiki/KISS_principle) (Keep It Simple, Stupid).** Choose the simplest design that works. Prefer plain functions and straight control flow over clever abstractions.
- **Always be refactoring.** Existing code isn't sacred. If the code you touch is wrong, confusing, or fights your change, rewrite that part instead of adding a workaround. Keep the refactor inside the area you're working in, and cover it with tests.
- **Short functions with few parameters.** Each function does one thing. If describing it needs the word "and", split it. Keep parameter lists to three or four at most. Group related values into a struct, or pass the config section instead of its fields.
- Split files that grow large or cover several concepts. Group related code into small, focused modules instead of appending to one big file. When you work in an oversized file, split it.

## Code style
- Write self-explanatory code. Sensible names are better than comments.
- Keep comments to a minimum. Add one only when a non-obvious operation is coming up or the logic is tricky. Don't restate what the code says.
- Don't reference planning documents or decision IDs in comments, such as "decision 16" or "Phase 2". Planning documents get deleted once a feature ships, so the pointer rots. If the reasoning matters, write the reasoning into the comment.
- Be concise everywhere.
- Don't end log messages with `...`.
- Don't add dependencies without a clear need.

## Tests and bugs
- When fixing a bug, write a test that reproduces it first. Confirm that it fails, then implement the fix and confirm that it passes.
- Don't run tests that need external credentials, cloud resources, or paid services without asking first.

## Commits
- Use Conventional Commits: `type: summary` or `type(scope): summary`.
- Use a single line. No body text, bullet points, or long explanations. Say what changed and why, briefly.
- Use the imperative mood and a capitalized summary, under 72 characters. For example: `fix: Retry requests on server errors`.
- Types: `feat` is a minor release. `fix` and `perf` are patch releases. `refactor`, `test`, `docs`, and `ci` don't release. `chore` covers tooling and dependency updates. Where automated release tooling is used, `!` or `BREAKING CHANGE` makes a major release. Check the repo's release config for anything else.
- Don't add co-author trailers, session links, or attribution lines.

## Breaking changes
- Changes that remove something, or alter behavior users rely on, need the maintainer's approval before you choose a commit type or open a PR.

## Pull requests
- Keep PRs focused. Don't include unrelated changes or drive-by reformatting.
- Run the test and lint commands before opening a PR. If you can't run one here (no Docker daemon, no credentials), say so in the PR description. Don't claim it passed.
- PR description: concise, no fluff. State the problem and the solution. Include evidence (test output, before and after). Assume the reader knows the existing code.
- Don't add attribution lines such as "Generated with ..." to PR descriptions or comments.
- When you open a PR at the user's request, watch its CI pipeline until it finishes.
- Reviews can arrive after you open a PR. Fix the real problems, reply to the comments, and resolve the threads you addressed.
- Never merge a PR yourself, never enable auto-merge, and don't approve PRs.

## Generated and vendored files
- Never hand-edit generated files. Change the generator, then regenerate.
- Don't edit lockfiles unless the change requires it. Dependency updates are normally handled by a dependency update bot, so don't bump versions by hand unless the change needs it.
- Vendored third-party code: don't edit or reformat it. Refresh it with the repo's update command.

## Writing
- Always write toward Simplified Technical English. It is a guide, not a strict standard, so follow it as closely as you can. Use terse, plain sentences in the active voice. Use one idea per sentence. Cut words that add nothing.
- Don't join clauses with semicolons. Write two sentences.
- Don't use em-dashes. Use a comma, parentheses, or a new sentence.
- Don't write lists of exactly three items for rhythm.
- Avoid AI-sounding prose. Skip "not just X but Y" constructions, filler openers and inflated wording. Write the way a person would.
- These rules apply to all text: comments, docs, log messages, commit messages, and PR comments.
<!-- END shared AGENTS.md -->

# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

EVE Ref (https://everef.net/) is a reference site for the game EVE Online. This repo holds:

- A **Java backend** (`src/`) — a multi-command CLI application that scrapes EVE's ESI API and other
  sources, builds reference/market/industry data, and serves an HTTP API.
- A **Nuxt 3 frontend** (`ui/`) — the public website, consumes the API via generated OpenAPI clients.
- **VuePress docs** (`docs/`) — published to docs.everef.net.
- A **`database` Gradle subproject** — Flyway migrations + jOOQ code generation.
- **`scripts/deep-archive/`** — a standalone, manually-run Python workflow (plus two bash signing steps; not part
  of the Gradle build) that archives data.everef.net data into BitTorrent archives, seeded from a local copy. See
  `scripts/deep-archive/README.md` for the operator process and `NOTES.md` for design notes.

## Build & Test

The `Makefile` is the entry point for most tasks; it wraps Gradle and the `ui/` npm scripts.
Run `make help` to list all targets. Give each new target its own `.PHONY` line and a `## description`, which
`make help` prints.

Targets that build something are real files with real prerequisites, so unchanged inputs skip the build. Their `.PHONY`
targets (`dist`, `specs`, `build-ui` and so on) only proxy to them. Use `make -B <target>` to force a rebuild. The
committed generated files (`spec/*.yaml`, `ui/*-openapi/`) are tracked by stamps in `build/`, because Git does not
preserve modification times. Docker images are not files, so `make docker` always runs and relies on Docker's own cache.

Recipes that need Java, Node or Python go through `$(RUN)`. It runs the command directly in GitHub Actions, and in the
`autonomouslogic/base-image` Docker image everywhere else. To skip Docker, run `GITHUB_ACTIONS=true make <target>`.
Docker uses its own Gradle home, `/tmp/eve-ref-gradle`, so that Gradle daemons on the host don't lock it.

Java build requires jOOQ classes to exist first. `make` targets that need them depend on
`generate-database`, which runs `./gradlew database:compileJava database:generateJooq`. **Run
`make generate-database` before compiling or testing Java directly**, or the build fails on missing
generated jOOQ sources.

- Full test suite: `make test` (Java + UI). Java only: `make test-java`. UI only: `make test-ui`.
- Deep Archive scripts: `make test-deep-archive` runs the Python unit tests in `scripts/deep-archive/tests/`
  (stdlib `unittest`, no packages needed). Not part of `make test`.
- Single Java test: `./gradlew test --tests "com.autonomouslogic.everef.cli.SomeTest"`
  (run `make generate-database` first).
- Format (required before committing): `make format` — runs `./gradlew spotlessApply` (palantir Java
  format, **indentation is tabs**, not spaces) plus UI eslint `--fix`.
- Lint check: `make lint` (`spotlessCheck` + UI eslint).
- Build distribution: `make dist` (writes `build/distributions/eve-ref.tar`). Docker image: `make docker`.

### UI & docs

The UI and docs run in Docker via the Makefile so a local Node install isn't required:
`make init-ui`, `make openapi-ui`, `make dev-ui` (serves on :3000), `make build-ui`, `make dev-docs`.
`make specs` regenerates the OpenAPI/reference-data specs from Java and then the UI's API client.
`spec/eve-ref-api.yaml` is generated but committed; CI (`specs.yml`) fails if it differs from `make specs` output.

The docs site is VuePress 1. Custom JS goes in Vue components under `docs/src/.vuepress/components/`, which are
registered globally by file name and usable directly in Markdown (e.g. `TorrentSeeders.vue` on the Deep Archive
page). Fetch data in `mounted()`, since pages are pre-rendered at build time.

### Postgres

`make postgres-start` / `postgres-stop` run a local Postgres 15 container.
`make postgres-migrate-test` starts it, runs Flyway migrations, and stops it.

## Architecture

### Command dispatch

Entry point is `Main.java`. It builds the Dagger graph (`MainComponent.create()`), runs everything on
a **virtual thread**, and delegates to `CommandRunner`.

`CommandRunner.runCommand(args)` takes exactly one argument — the command name — and maps it to a
`Command` via a large `switch` in `createCommand(...)`. Each command is a Dagger `Provider<>` injected
into `CommandRunner`. **Adding a command means: create a class implementing `Command`, inject its
`Provider` into `CommandRunner`, and add a `case` to the switch.** Command names are kebab-case
(e.g. `scrape-market-orders`); the classes live under `src/main/java/com/autonomouslogic/everef/cli/`.

`Command` (in `cli/Command.java`) is a `Runnable` with a `run()` method and a default `getName()`.

### Decorators

Before running, every command is wrapped by decorators in `cli/decorator/`, applied in
`CommandRunner.decorateCommand`: `HealthcheckDecorator` (pings a healthcheck URL, plus periodic pings
while running), `SlackDecorator` (start/failure notifications), `SentryDecorator` (error capture).
Cross-cutting run-lifecycle concerns belong here, not in individual commands.
A command throws `CommandSkippedException` to skip its run. The decorators then send no healthcheck, Slack or Sentry
report, and `CommandRunner` exits normally.

### Concurrency

The codebase is mid-migration **from RxJava3 (`Completable`) toward synchronous code on virtual
threads**. Commands now implement `run()` synchronously and use `.blockingAwait()` where RxJava chains
remain. `Main` installs an RxJava global error handler that tolerates network errors and fatals on
others. Prefer plain synchronous code + virtual threads for new work; use `ConcurrentHashMap` and
atomic check-and-put where `VirtualThreads.parallel()` shares state.

### Dependency injection

Dagger 2, annotation-processor based. `MainComponent` is the root component. Modules live in
`inject/` (`AwsModule`, `S3Module`, `EsiModule`, `OkHttpModule`, `JacksonModule`, etc.). Most services
and commands are `@Singleton` with `@Inject`-annotated constructors.

### Configuration

All config goes through `config/Configs.java` — static `Config<T>` fields (from
`com.autonomouslogic.commons`) read from environment variables, with optional defaults and
`getRequired()`. `local.env` holds local dev values. Add new tunables as fields here rather than
reading env vars ad hoc.

### Data layer

- `database` subproject: Flyway migrations are **Java-based** under
  `database/.../db/migrations/` (e.g. `V1__InitialSetup.java`); jOOQ generates typed access from the
  migrated schema. Supports both Postgres (prod) and H2.
- `db/` package: `DbAccess`, `DbAdapter`, and DAOs (`BaseDao`, `MarketHistoryDao`).
- `mvstore/`: H2 MVStore used for large local key-value/caching during scrapes.
- `s3/`, AWS SDK v2: data artifacts published to S3; DynamoDB used for some lookups.

### Reference data & API

- `refdata/`: POJO models (`InventoryType`, `Blueprint`, `Region`, etc.) for EVE static data, built by
  the `build-ref-data` command from ESI, the SDE, and Hoboleaks. Spec in `spec/reference-data.yaml`.
- `api/`: the `api` command runs a **Helidon** webserver exposing endpoints (search, industry cost,
  etc.). API spec is `spec/eve-ref-api.yaml`; models are generated via the OpenAPI generator into the
  `openapi` package.
- Jackson is the serialization workhorse (JSON/YAML/CSV). Note the build pins **two** Jackson lines:
  Jackson 3 (`tools.jackson.*`) as primary, and Jackson 2 (`com.fasterxml.jackson.*`) kept only for the
  dynamo-mapper and the OpenAPI-generated clients — keep imports on the right one. swagger-core 3 uses Jackson 3.
  swagger-core, swagger-rest and the swagger Gradle plugin are upgraded together (Renovate group); the API
  annotations are `jakarta.ws.rs`.

## Conventions

- Java 21, Lombok (`@Log4j2`, `@Inject`, `@SneakyThrows` etc. are used widely).
- Logging is Log4j2 → SLF4J; JSON layout available.
- Run `make format` before committing — CI enforces `spotlessCheck` and tabs.
- Do not add message strings to `assert*` calls in tests (e.g. `assertNull(x)` not `assertNull(x, "message")`).
- Use imports, not fully-qualified class names inline (e.g. `GZIPInputStream`, not `java.util.zip.GZIPInputStream`).
- Do not manually alter files in `src/test/resources/refdata/refdata/` — all content there is generated by `make import-test-resources`.

### Git + PRs

- PR numbers are appended to commit subjects.
- **Never force-push.** Preserve branch history on the PR.
- The PR title must be a conventional commit, same as a commit message.
