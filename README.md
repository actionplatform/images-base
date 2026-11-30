<p align="center">
  <img src="https://raw.githubusercontent.com/actionplatform/action-platform/master/docs/assets/icon.svg" alt="Action Platform" width="120">
</p>

<h1 align="center">images-base</h1>

<p align="center">
  <strong>Build and runtime base images for every language the templates produce — one entrypoint, six verbs, the same everywhere.</strong>
</p>

<p align="center">
  <a href="https://github.com/actionplatform/images-base/releases"><img alt="release" src="https://img.shields.io/github/v/release/actionplatform/images-base?style=flat-square&logo=github&label=release&color=2ea44f"></a>
  <a href="https://github.com/actionplatform/images-base/actions/workflows/code-quality.yml"><img alt="code quality" src="https://img.shields.io/github/actions/workflow/status/actionplatform/images-base/code-quality.yml?branch=master&style=flat-square&logo=githubactions&logoColor=white&label=code%20quality"></a>
  <a href="https://github.com/actionplatform/images-base/pkgs/container/build-python"><img alt="registry" src="https://img.shields.io/badge/registry-ghcr.io-2496ed?style=flat-square&logo=docker&logoColor=white"></a>
  <a href="https://github.com/actionplatform/images-base/blob/master/LICENSE"><img alt="license" src="https://img.shields.io/github/license/actionplatform/images-base?style=flat-square&color=2ea44f"></a>
</p>

---

Every language you ship needs two images: one with the toolchain to build it, one slim runtime to run it. Written per project, they drift: a different `npm ci` here, a different `go build` flags there, a Lambda package built against the wrong Python. **images-base** is that pair for Python, Node, Go, Java/Kotlin, Ruby, PHP, Rust and C#, with one entrypoint, `ap-build`, and six verbs that mean the same thing in every language. CI, a developer's machine and the platform's worker run the same commands.

## Quickstart

```bash
docker run --rm -v "$PWD:/w" ghcr.io/actionplatform/build-node install build test lint package
```

The image knows its language; what each verb runs is the language's convention, or the line in `AP_BUILD_<VERB>` (see [ap-build](#ap-build)).

## Images

| | Build image | Versions (**default**) | Toolchain | Runtime image |
|:-:|---|---|---|---|
| <img src="assets/icons/python.svg" width="28" alt="Python"> | `build-python` | 3.11 · **3.12** · 3.13 · 3.14 | <img src="assets/icons/poetry.svg" width="14" alt=""> poetry · aws-sam-cli | `runtime-python` — `python:<version>-slim`, non-root, `python3` as entrypoint (distroless ships only the Debian Python) |
| <img src="assets/icons/nodejs.svg" width="28" alt="Node.js"> | `build-node` | **22** · 24 · 26 | <img src="assets/icons/npm.svg" width="14" alt=""> npm | `runtime-node` — distroless `nodejs<version>` |
| <img src="assets/icons/go.svg" width="28" alt="Go"> | `build-go` | 1.26 · **1.27** | `GOTOOLCHAIN=auto`, `CGO_ENABLED=0` | `runtime-go` — distroless `static` |
| <img src="assets/icons/java.svg" width="28" alt="Java"> <img src="assets/icons/kotlin.svg" width="28" alt="Kotlin"> | `build-java` | 17 · **21** · 25 | <img src="assets/icons/maven.svg" width="14" alt=""> Maven 3.9 — Java and Kotlin | `runtime-java` — distroless `java<version>` |
| <img src="assets/icons/ruby.svg" width="28" alt="Ruby"> | `build-ruby` | **3.3** · 3.4 · 4.0 | bundler · a compiler for native gems | `runtime-ruby` — `ruby:<version>-slim`, non-root (no distroless Ruby exists) |
| <img src="assets/icons/php.svg" width="28" alt="PHP"> | `build-php` | **8.5** | <img src="assets/icons/composer.svg" width="14" alt=""> composer · a static PHP CLI per target arch (static-php-cli, checksum pinned) | `runtime-php` — `debian:bookworm-slim`, non-root; the package carries its own PHP |
| <img src="assets/icons/rust.svg" width="28" alt="Rust"> | `build-rust` | 1.90 · **1.100** | rustup · musl · cargo-zigbuild to cross-link arm64/x86_64 | `runtime-rust` — distroless `static` |
| <img src="assets/icons/csharp.svg" width="28" alt="C#"> | `build-csharp` | **10.0** | .NET SDK 9.0 and 10.0 (`global.json` picks) | `runtime-csharp` — `dotnet/runtime-deps`, the package is self-contained |

Every build image also carries `git`, `make`, `zip` and `ap-build` — `make` for `sam build`'s Makefile, `git` and `curl` for CI jobs that run inside the image. `build-python` installs its tools — poetry, poetry-plugin-export, aws-sam-cli — at the exact versions in [`images/python/tools.txt`](images/python/tools.txt) (Dependabot bumps them), in a virtualenv at `/opt/tools`, apart from the interpreter's own packages. `AP_PYTHON` defaults to the interpreter's version, so a Lambda package targets the Python the image runs.

The build images run as root on purpose: CI jobs and `docker run -v "$PWD:/w"` write into a mounted checkout owned by the host's user, which a fixed non-root user inside the image cannot write. The runtime images run as `nonroot`. Upstream images are followed by tag (`python:3.12-slim`), not digest, so a rebuild picks up their security fixes; an app pins what it runs through the immutable `<version>-<release>` tags. The build and runtime images of one version run the same language version. [`versions.json`](versions.json) lists each language's versions, the upstream image each one starts from, and the default.

Published on `ghcr.io/actionplatform/<image>` for `linux/amd64` and `linux/arm64`:

| Tag | Example | Is |
|---|---|---|
| `<language version>` | `build-python:3.13` | that language version, newest images-base release |
| `<language version>-<release>` | `build-python:3.13-0.2.0` | that language version, pinned to an images-base release (`-0.2` follows its patches) |
| `<release>`, `<major.minor>`, `<major>`, `latest` | `build-python:0` | the language's **default** version |

`<language version>` and the release aliases move with every images-base release; `<language version>-<release>` never changes.

A Dockerfile picks the version with an argument:

```dockerfile
ARG PYTHON_VERSION=3.12
FROM ghcr.io/actionplatform/build-python:${PYTHON_VERSION} AS build
```

## ap-build

The entrypoint. `ap-build <verb>…` runs, in the current directory, the line in `AP_BUILD_<VERB>` — the language's convention when the variable is not set:

```bash
AP_LANGUAGE=node AP_BUILD_TEST="vitest run" ap-build install test
```

`AP_LANGUAGE` names the language. Each build image sets it to its own; `build-java` says `java`, so a Kotlin project passes `AP_LANGUAGE=kotlin` for its own `lint`. Outside the images, set it.

`AP_BUILD_MAIN`, `AP_BUILD_JAR`, `AP_BUILD_BIN` and `AP_BUILD_PROJECT` name what `package` ships (below).

The platform keeps an app's configuration and hands `ap-build` its `[build]` table when it runs a build. A checkout that has a `platform.toml` keeps what the file says over the environment.

| Verb | <img src="assets/icons/python.svg" width="14" alt=""> python | <img src="assets/icons/nodejs.svg" width="14" alt=""> node | <img src="assets/icons/go.svg" width="14" alt=""> go | <img src="assets/icons/java.svg" width="14" alt=""> java · kotlin | <img src="assets/icons/ruby.svg" width="14" alt=""> ruby | <img src="assets/icons/php.svg" width="14" alt=""> php | <img src="assets/icons/rust.svg" width="14" alt=""> rust | <img src="assets/icons/csharp.svg" width="14" alt=""> csharp |
|---|---|---|---|---|---|---|---|---|
| `install` | `poetry install` | `npm ci` | `go mod download` | `mvn dependency:go-offline` | `bundle install` | `composer install` | `cargo fetch --locked` | `dotnet restore` |
| `build` | — | `npm run build` | `go build ./...` | `mvn -DskipTests package` | — | — | `cargo build --release` | `dotnet build -c Release` |
| `test` | `pytest` | `npm test` | `go test ./...` | `mvn test` | `bundle exec rspec` | `composer test` | `cargo test` | `dotnet test` |
| `lint` | `ruff check && ruff format --check` | `npm run lint` | `go vet ./...` | `mvn checkstyle:check` | `bundle exec rubocop` | `composer lint` | `cargo fmt --check && cargo clippy` | `dotnet format --verify-no-changes` |
| `start` | `uvicorn app:app --port $PORT` | `node dist/server.js` | `./bootstrap` | `java -jar app.jar --server.port=$PORT` | `rackup -s webrick -p $PORT` | `php -S 0.0.0.0:$PORT -t public` | `./bootstrap` | `./bootstrap` |
| `package` | wheel + deps for the target platform | `dist/` + pruned `node_modules` | static `bootstrap` from `./cmd/server` | `target/*.jar` → `app.jar` | app + `vendor/bundle` | app + production `vendor/` + static `bin/php`, `bootstrap` | static musl `bootstrap` | self-contained `dotnet publish`, `bootstrap` |

`package` assembles what a **Lambda Web Adapter** function runs, under `AP_ARTIFACTS` (default `.ap-build/package`): the app, its dependencies and `run.sh` — `exec <start>` — for the managed runtimes, or `bootstrap` for Go on `provided.al2023`. `AP_ARCH` (`arm64`, default, or `x86_64`) and `AP_PYTHON` (`3.12`) pick the target. Ruby and Node package for the machine's own arch, since their gems and addons with native code compile where they install: an `AP_ARCH` other than the host's stops the package, and the function deploys on the host's arch. A project with its own `AP_BUILD_PACKAGE` line runs that instead and still gets `run.sh`; `AP_BUILD_MAIN` names the Go package to build; `AP_BUILD_JAR` the jar to ship when `target/` holds more than one (Java and Kotlin stop otherwise); `AP_BUILD_BIN` the Rust binary; `AP_BUILD_PROJECT` the .NET project.

The contract every web project honours: **serve HTTP on `$PORT`**. That is what lets one cloud overlay deploy every language.

A verb prints the line it runs and exits with its status; an empty line is a no-op. `pip install .` gives the same command on a machine without Docker.

`sam-build` leaves `.aws-sam/build` the way `sam build` does — the function packaged by `package` under `.aws-sam/build/<Function>` (the one `build-<Function>` target of the Makefile) and `template.yaml` with its `CodeUri` pointing there — so `sam deploy` and `sam local` follow on a machine without `make`.

### Windows

`ap-build` runs on Windows (PowerShell, no `make`, no WSL): a line goes through `sh` when one is on PATH and through `cmd` otherwise, and the defaults work in both. `run.sh` and `bootstrap` are written with LF endings; `sam deploy` zips them as executable on any OS. On a machine, the deps of the target come from where they can: Python wheels for the Lambda platform, Go, Java, Kotlin and C# cross-build anywhere; a Node or Ruby dependency with native code, PHP without a local PHP, and Rust without `cargo-zigbuild` build in the language's build image instead (`docker run --rm -v "${PWD}:/w" ghcr.io/actionplatform/build-<lang> sam-build`). CI runs the tests and a `sam-build` of the Python and Node templates on `windows-latest` with neither `sh` nor `make` on PATH.

```powershell
pip install "ap-build @ git+https://github.com/actionplatform/images-base@v0.5.0"
ap-build sam-build
sam deploy
```

## Runtime images

A container-shipped app ends in the language's runtime image — two stages, the same shape for every language:

```dockerfile
ARG NODE_VERSION=22
FROM ghcr.io/actionplatform/build-node:${NODE_VERSION} AS build
COPY . .
RUN ap-build install build

FROM ghcr.io/actionplatform/runtime-node:${NODE_VERSION}
COPY --from=build /w/dist /app/dist
COPY --from=build /w/node_modules /app/node_modules
CMD ["dist/server.js"]
```

`runtime-python`'s entrypoint is `python3` on purpose: an app's image gives only the arguments (`CMD ["-m", "uvicorn", "app:app", …]`), the same way the distroless Node and Java runtimes take theirs. Every runtime runs as `65532:65532`, owner of `/app`.

Lambda packages keep the managed runtimes (`python3.12`, `nodejs22.x`, `java17`, `provided.al2023` for Go, PHP, Rust and C#, `ruby3.3`); distroless is for containers.

## How it fits in Action Platform

The images are the build half of [Action Platform](https://github.com/actionplatform/action-platform): the same language versions the [templates](https://github.com/actionplatform/templates) pin, the same verbs the platform's worker and CI call.

| Where | How |
|---|---|
| the platform's worker | `ap-build package` — the artefact `sam deploy` ships |
| CI (`ci-github`, `ci-gitlab`, `ci-jenkins`) | `container: ghcr.io/actionplatform/build-<lang>` and `ap-build test lint` — one workflow shape for every language |
| a developer's machine | `docker run … ap-build test`, or the toolchain already there and the same verbs — `ap-build sam-build` where `sam build` has no `make` |

## The contract with the templates

CI renders one web template per language from `actionplatform/templates` **for every version in `versions.json`** (the template's `_<language>_version` set to it), lays the `aws/lambda` overlay on it and runs `install build test lint package` inside the freshly built image — a template and its image cannot drift apart unnoticed. A runtime job then builds the app's container image from both images, starts it and calls `/health` — on amd64 for every version, and again on a native arm64 runner for each language's default. `ap-build` itself runs on Python 3.11 and newer, so it works inside every Python image.

## Releasing

`action-platform release` cuts `vX.Y.Z`; the tag publishes every image (`publish.yml` refuses anything but a `vX.Y.Z` tag).

## Contributing

Read [CONTRIBUTING.md](https://github.com/actionplatform/action-platform/blob/master/CONTRIBUTING.md) in the main repository first — git-flow branches, Conventional Commits, one pull request per change. Vulnerabilities go through [SECURITY.md](https://github.com/actionplatform/action-platform/blob/master/SECURITY.md), never through a public issue.

## License

[MIT](LICENSE).
