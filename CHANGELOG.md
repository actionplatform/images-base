# Changelog

## v0.9.0 — 2026-12-28

### Bug Fixes
- **ap-build:** read the host arch whatever its case (#57)
- **ap-build:** package Ruby and Node for the host arch (#57)

### Tests
- **ap-build:** set the language through the environment (#57)

### CI
- package the windows node template on Node 24 (#57)

### Style
- **ap-build:** format the host arch lookup (#57)

### Chores
- **deps:** bump aws-sam-cli to 1.175.0 and poetry to 2.5.3 (#102) (#103)

## v0.8.2 — 2026-12-28

### Chores
- **deps:** bump docker/login-action from 3 to 4 (#12)
- **deps:** bump actions/setup-python from 6 to 7 (#15)
- **deps:** bump docker/metadata-action from 5 to 6 (#16)

## v0.8.1 — 2026-12-28

### Bug Fixes
- **images:** set the language of each build image (#94) (#95)

## v0.8.0 — 2026-12-28

### Features
- **ap-build:** take language and verb lines from the environment (#91) (#92)

### Chores
- **platform:** remove platform.toml (#89) (#90)

## v0.7.0 — 2026-12-27

### Features
- **images:** add rust 1.100 build and runtime images (#86) (#87)

## v0.6.0 — 2026-12-19

### Features
- resolve manylinux_2_28 wheels besides manylinux2014 (#79) (#84)
- fail a Python package that lacks its dependencies (#78) (#83)

### Bug Fixes
- judge the lock's markers for the Lambda target, not the build host (#81) (#82)
- stop the package on a failed dependency install with pip's error (#77) (#80)
- align the platform.toml scope with the hosted platform (#73) (#74)

### Docs
- **agents:** forbid AI references (#66) (#67)

### CI
- fetch the aws/lambda overlay from apx-aws (#68) (#69)
- skip the aws/lambda overlay for ruby templates (#62) (#63)

### Chores
- **platform:** declare a docker target per published image (#75) (#76)
- **platform:** declare scopes and the deploy target (#71)

## v0.5.0 — 2026-11-29

### Features
- **ap-build:** runs on Windows (PowerShell, no `make`, no WSL): a line goes through `sh` when one is on PATH, else the native shell, and the defaults work in both (node install picks `npm ci`/`npm install` itself, Go cross-compiles through the environment, the Python wheel is globbed in Python). `run.sh`/`bootstrap` are written with LF endings, files are read as UTF-8, and composer without a local PHP stops on a non-Linux host instead of running the Linux static PHP (#53)
- **ap-build:** `sam-build` leaves `.aws-sam/build` the way `sam build` does — the Makefile's one `build-<Function>` target packaged by `package` under `<Function>/`, and `template.yaml` with its `CodeUri` pointing there — so `sam deploy` and `sam local` follow on a machine without `make` (#53)

### CI
- **windows:** the unit tests and a `sam-build` of the python and node templates with the aws/lambda overlay on `windows-latest`, with neither `sh` nor `make` on PATH; the function is zipped with SAM's own Lambda permissions and checked, and the built template passes `sam validate --lint` (#53)

## v0.4.0 — 2026-11-29

### Features
- **ap-build:** php, rust and csharp answer every verb, and `package` writes `bootstrap` for `provided.al2023` and the docker overlay: PHP ships the app with its production `vendor/` and a static PHP CLI for the target arch (static-php-cli 8.5.8, sha256 pinned) behind `php -S`, with Laravel's storage, caches and SQLite under /tmp; Rust one static musl binary, cross-linked by cargo-zigbuild; C# a self-contained `dotnet publish` of the web project (#47)
- **images:** build-/runtime- php 8.5, rust 1.90 and csharp 10.0 (#47)

### Bug Fixes
- **ci:** the runtime smoke passes the Go version to the template as is (#49)

## v0.3.1 — 2026-11-28

### Bug Fixes
- **ci:** drop Python 3.10 and render a full go directive in the runtime smoke

## v0.3.0 — 2026-09-27

### Bug Fixes
- **runtime:** /app belongs to the non-root user in Python and Ruby
- **ap-build:** the JVM package ships the jar it was told, or stops
- **ap-build:** a Python package installs poetry.lock's versions
- **ap-build:** the Ruby package carries its installed gems
- **build-python:** pinned tools in a venv; AP_PYTHON from the interpreter

### Docs
- **readme:** six verbs, moving tags, the runtime contract

### Tests
- import ap_build at the top

### CI
- run every runtime image with a real app before it ships
- **publish:** images publish from a vX.Y.Z tag only

### Style
- format ap_build

## v0.2.1 — 2026-09-27

### Bug Fixes
- **ap-build:** go build takes amd64, not x86_64

## v0.2.0 — 2026-09-27

### Features
- **images:** one image per language version, tagged by it
- **ap-build:** run on Python 3.10 and newer

## v0.1.0 — 2026-09-19

### Features
- **ap-build:** start verb and a per-language package for the Lambda Web Adapter

### Bug Fixes
- **ap-build:** package projects poetry does not build, and take the overlay from the plugin in CI

## v0.0.2 — 2026-09-16

### CI
- **publish:** ghcr only — the secrets expression made the workflow invalid

## v0.0.1 — 2026-09-16

### Features
- build and runtime base images for python, node, go, java and ruby with the ap-build entrypoint

### CI
- ruff rule set, check=False on subprocess; README with the icons
