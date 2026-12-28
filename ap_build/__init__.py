"""ap-build: one verb per step — install, build, test, lint, package, start — the same in every language.

What a verb runs comes from `AP_BUILD_<VERB>`, else the convention of the language in `AP_LANGUAGE`. A checkout that has a platform.toml keeps what its `[build]` and `[project] language` say.

`package` produces what a Lambda Web Adapter function runs: the app and its dependencies under `AP_ARTIFACTS`, plus `run.sh` (managed runtimes) with the start command baked in — or `bootstrap` (Go, PHP, Rust, C#: provided.al2023). `start` runs the command that serves HTTP on `$PORT`. `sam-build` leaves what `sam build` would, packaged the same way, on a machine without make.

A line runs through `sh` when one is on PATH, else through the native shell (cmd on Windows).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
from collections import deque
from pathlib import Path

from packaging.markers import Marker

VERBS = ("install", "build", "test", "lint", "package", "start")
SAM_BUILD = "sam-build"
LANGUAGES = ("python", "node", "go", "java", "kotlin", "ruby", "php", "rust", "csharp")

ARCH = os.environ.get("AP_ARCH", "arm64")
PY_PLATFORM = {
    "arm64": ("manylinux_2_28_aarch64", "manylinux2014_aarch64"),
    "x86_64": ("manylinux_2_28_x86_64", "manylinux2014_x86_64"),
}
PY_MACHINE = {"arm64": "aarch64", "x86_64": "x86_64"}
GO_ARCH = {"arm64": "arm64", "x86_64": "amd64"}
PY_VERSION = (
    os.environ.get("AP_PYTHON") or f"{sys.version_info.major}.{sys.version_info.minor}"
)
INSTALL_TAIL = 15
MIN_BYTES_PER_REQUIREMENT = 16 * 1024
REQUIREMENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
GO_MAIN = "./cmd/server"
RUST_TARGET = {
    "arm64": "aarch64-unknown-linux-musl",
    "x86_64": "x86_64-unknown-linux-musl",
}
DOTNET_RID = {"arm64": "linux-arm64", "x86_64": "linux-x64"}
HOST_ARCH = {"aarch64": "arm64", "arm64": "arm64"}.get(
    platform.machine().lower(), "x86_64"
)
CACHE = Path(os.environ.get("AP_CACHE") or Path.home() / ".cache" / "ap-build")

PHP_VERSION = "8.5.8"
PHP_URL = "https://dl.static-php.dev/static-php-cli/common/php-{version}-cli-linux-{arch}.tar.gz"
PHP_SHA256 = {
    "arm64": "af995ef6b3187b39932a00714dfb97e44bfa40a9243c4c29f61f19d583950753",
    "x86_64": "517a18e0f0874de35669fe134eb3c52508e128a6d1da5bf890760cb800ada410",
}
PHP_ARCH = {"arm64": "aarch64", "x86_64": "x86_64"}
COMPOSER_VERSION = "2.11.3"
COMPOSER_URL = "https://getcomposer.org/download/{version}/composer.phar"
COMPOSER_SHA256 = "04f8b003da4e3a2459056591fbfebd02b4dc3e5adeb158616b90cf55a65113ec"
PHP_SERVE = "php -S 0.0.0.0:${PORT:-8080} -t public"

DEFAULTS: dict[str, dict[str, str]] = {
    "python": {
        "install": "poetry install --no-interaction",
        "build": "",
        "test": "poetry run pytest -q",
        "lint": "poetry run ruff check . && poetry run ruff format --check .",
        "start": "python -m uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080}",
    },
    "node": {
        "install": "npm ci --no-audit --no-fund",
        "build": "npm run build",
        "test": "npm test",
        "lint": "npm run lint",
        "start": "node dist/server.js",
    },
    "go": {
        "install": "go mod download",
        "build": "go build ./...",
        "test": "go test ./...",
        "lint": "go vet ./...",
        "start": "./bootstrap",
    },
    "java": {
        "install": "mvn -B -q dependency:go-offline",
        "build": "mvn -B -q -DskipTests package",
        "test": "mvn -B -q test",
        "lint": "mvn -B -q checkstyle:check",
        "start": "java -jar app.jar --server.port=${PORT:-8080}",
    },
    "kotlin": {
        "install": "mvn -B -q dependency:go-offline",
        "build": "mvn -B -q -DskipTests package",
        "test": "mvn -B -q test",
        "lint": "mvn -B -q verify -DskipTests",
        "start": "java -jar app.jar --server.port=${PORT:-8080}",
    },
    "ruby": {
        "install": "bundle install",
        "build": "",
        "test": "bundle exec rspec",
        "lint": "bundle exec rubocop",
        "start": "bundle exec rackup -s webrick -o 0.0.0.0 -p ${PORT:-8080}",
    },
    "php": {
        "install": "composer install --no-interaction",
        "build": "",
        "test": "composer test",
        "lint": "composer lint",
        "start": PHP_SERVE,
    },
    "rust": {
        "install": "cargo fetch --locked",
        "build": "cargo build --release --locked",
        "test": "cargo test --locked",
        "lint": "cargo fmt --check && cargo clippy --locked --all-targets -- -D warnings",
        "start": "./bootstrap",
    },
    "csharp": {
        "install": "dotnet restore",
        "build": "dotnet build -c Release --no-restore",
        "test": "dotnet test -c Release",
        "lint": "dotnet format --verify-no-changes",
        "start": "./bootstrap",
    },
}


def manifest_of(root: Path, name: str) -> dict:
    path = root / name

    if not path.exists():
        return {}

    with path.open("rb") as handle:
        return tomllib.load(handle)


def manifest(root: Path) -> dict:
    return manifest_of(root, "platform.toml")


def language_of(root: Path) -> str:
    project = manifest(root).get("project") or {}
    language = project.get("language") or os.environ.get("AP_LANGUAGE", "")

    if language not in LANGUAGES:
        raise SystemExit(
            f"ap-build: language {language!r} is not one of {', '.join(LANGUAGES)}: set AP_LANGUAGE"
        )

    return language


def build_value(root: Path, key: str) -> str | None:
    """What the project says for `key`, a verb or `main`, `jar`, `bin`, `project`: [build] in platform.toml, else `AP_BUILD_<KEY>`."""
    own = (manifest(root).get("build") or {}).get(key)

    if own is None:
        own = os.environ.get(f"AP_BUILD_{key.upper()}")

    return None if own is None else str(own)


def command(root: Path, verb: str) -> str:
    """The shell line for `verb`: the project's own under [build], else the language's default. `package` has no default line — it is assembled here."""
    own = build_value(root, verb)

    if own is not None:
        return own

    if verb == "package":
        return ""

    language = language_of(root)

    if (
        language == "node"
        and verb == "install"
        and not (root / "package-lock.json").is_file()
    ):
        return "npm install --no-audit --no-fund"

    return DEFAULTS[language][verb]


def shell(
    line: str,
    root: Path,
    env: dict[str, str] | None = None,
    tail: deque[str] | None = None,
) -> int:
    environment = {**os.environ, **(env or {})}
    native = not shutil.which("sh")

    if tail is None:
        if native:
            return subprocess.run(
                line, shell=True, cwd=root, env=environment, check=False
            ).returncode

        return subprocess.run(
            ["sh", "-c", line], cwd=root, env=environment, check=False
        ).returncode

    process = subprocess.Popen(
        line if native else ["sh", "-c", line],
        shell=native,
        cwd=root,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        bufsize=1,
    )

    assert process.stdout is not None

    for output in process.stdout:
        print(output, end="", flush=True)

        if output.strip() and not output.startswith("[notice]"):
            tail.append(output.rstrip())

    process.stdout.close()

    return process.wait()


def sh(line: str, root: Path, env: dict[str, str] | None = None) -> None:
    print(f"$ {line}", flush=True)
    code = shell(line, root, env)

    if code != 0:
        raise SystemExit(code)


def install(line: str, root: Path) -> None:
    """Run a dependency install; a failure stops the build and ends with the installer's own error lines."""
    print(f"$ {line}", flush=True)
    tail: deque[str] = deque(maxlen=INSTALL_TAIL)
    code = shell(line, root, tail=tail)

    if code != 0:
        raise SystemExit(
            f"ap-build package: the dependency install failed (exit {code}):\n"
            + "\n".join(tail)
        )


def copy_tree(source: Path, target: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True, symlinks=True)
    elif source.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def write_start(
    root: Path,
    artifacts: Path,
    name: str = "run.sh",
    line: str | None = None,
    env: str = "",
) -> Path:
    script = artifacts / name
    script.write_text(
        f'#!/bin/bash\nset -e\ncd "$(dirname "$0")"\n{env}exec {line or command(root, "start")}\n',
        encoding="utf-8",
        newline="\n",
    )
    script.chmod(0o755)

    return script


def fetch(url: str, sha256: str, target: Path) -> Path:
    """`url` saved at `target` once its sha256 matches; a cached copy that matches is reused."""
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == sha256:
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"$ fetch {url}", flush=True)

    request = urllib.request.Request(url, headers={"User-Agent": "ap-build"})

    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()

    digest = hashlib.sha256(data).hexdigest()

    if digest != sha256:
        raise SystemExit(f"ap-build: {url} has sha256 {digest}, expected {sha256}")

    target.write_bytes(data)

    return target


def static_php(arch: str) -> Path:
    """The static PHP CLI for `arch` (static-php-cli, pinned and checked), unpacked under the cache."""
    php = CACHE / f"php-{PHP_VERSION}-{arch}" / "php"

    if php.is_file():
        return php

    archive = fetch(
        PHP_URL.format(version=PHP_VERSION, arch=PHP_ARCH[arch]),
        PHP_SHA256[arch],
        php.parent / "php.tar.gz",
    )

    with tarfile.open(archive) as tar:
        member = tar.extractfile("php")

        if member is None:
            raise SystemExit(f"ap-build: {archive} has no php binary")

        php.write_bytes(member.read())

    php.chmod(0o755)
    archive.unlink()

    return php


def composer() -> str:
    """`composer` from PATH, else the pinned composer.phar run by PHP from PATH or the static PHP."""
    if shutil.which("composer"):
        return "composer"

    phar = fetch(
        COMPOSER_URL.format(version=COMPOSER_VERSION),
        COMPOSER_SHA256,
        CACHE / f"composer-{COMPOSER_VERSION}.phar",
    )
    php = shutil.which("php")

    if not php and platform.system() != "Linux":
        raise SystemExit(
            "ap-build: composer needs PHP on this machine: install PHP or Composer, or build in ghcr.io/actionplatform/build-php"
        )

    php = php or str(static_php(HOST_ARCH))

    return f'"{php}" "{phar}"'


def package(root: Path, artifacts: Path) -> None:
    """The app, its dependencies and its start script under `artifacts`, shaped for the Lambda Web Adapter."""
    own = build_value(root, "package")
    artifacts.mkdir(parents=True, exist_ok=True)

    if own:
        sh(own, root, {"AP_ARTIFACTS": str(artifacts)})
        write_start(root, artifacts)

        return

    PACKAGERS[language_of(root)](root, artifacts)


EXCLUDED = {
    ".git",
    ".ap-build",
    ".venv",
    ".code_quality",
    ".github",
    ".gitlab-ci.yml",
    "bitbucket-pipelines.yml",
    "Jenkinsfile",
    "tests",
    "test",
    "spec",
    "dist",
    "target",
    "node_modules",
    "vendor",
    "tmp",
    "log",
    "template.yaml",
    "samconfig.toml",
    "Makefile",
    "requirements",
    "DEPLOY.md",
    ".aws-sam",
}


def copy_sources(root: Path, artifacts: Path, extra: set[str] | None = None) -> None:
    skip = EXCLUDED | (extra or set())

    for item in root.iterdir():
        if item.name in skip or item.name.endswith((".lock", ".md")):
            continue

        copy_tree(item, artifacts / item.name)


def pip_platforms() -> str:
    return " ".join(f"--platform {tag}" for tag in PY_PLATFORM[ARCH])


def target_environment() -> dict[str, str]:
    return {
        "implementation_name": "cpython",
        "implementation_version": f"{PY_VERSION}.0",
        "os_name": "posix",
        "platform_machine": PY_MACHINE[ARCH],
        "platform_python_implementation": "CPython",
        "platform_release": "",
        "platform_system": "Linux",
        "platform_version": "",
        "python_full_version": f"{PY_VERSION}.0",
        "python_version": PY_VERSION,
        "sys_platform": "linux",
        "extra": "",
    }


def for_target(requirements: str) -> str:
    """The requirements that apply to the Lambda target, markers evaluated for it and removed: pip judges them against the build host's Python and skips every line a newer target needs."""
    environment = target_environment()
    kept: list[str] = []

    for line in requirements.splitlines():
        requirement, _, marker = line.partition(";")

        if not requirement.strip() or requirement.lstrip().startswith("#"):
            continue

        if marker.strip() and not Marker(marker.strip()).evaluate(environment):
            continue

        kept.append(requirement.strip())

    return "\n".join(kept) + "\n"


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def required_names(requirements: str) -> list[str]:
    found = (REQUIREMENT_NAME.match(line.strip()) for line in requirements.splitlines())

    return [normalized(match.group()) for match in found if match]


def tree_bytes(folder: Path) -> int:
    return sum(item.stat().st_size for item in folder.rglob("*") if item.is_file())


def verify_python(artifacts: Path, requirements: str) -> None:
    """Stop a package that cannot run: a requirement with no installed distribution, or a size no real install of that many requirements reaches."""
    names = required_names(requirements)

    if not names:
        return

    installed = {
        normalized(item.name.removesuffix(".dist-info").rsplit("-", 1)[0])
        for item in artifacts.glob("*.dist-info")
    }
    missing = [name for name in names if name not in installed]
    size = tree_bytes(artifacts)
    smallest = MIN_BYTES_PER_REQUIREMENT * len(names)

    if missing or size < smallest:
        raise SystemExit(
            f"ap-build package: the package is {size} bytes (at least {smallest} expected) "
            f"and has {len(names) - len(missing)} of {len(names)} requirements installed"
            + (f"; missing: {', '.join(missing)}" if missing else "")
        )


def package_python(root: Path, artifacts: Path) -> None:
    pip = (
        f'python -m pip install --quiet --upgrade --target "{artifacts}" '
        f"{pip_platforms()} --python-version {PY_VERSION} "
        f"--implementation cp --only-binary=:all:"
    )
    poetry = (manifest_of(root, "pyproject.toml").get("tool") or {}).get("poetry") or {}

    requirements = root / ".ap-build" / "requirements.txt"
    requirements.parent.mkdir(parents=True, exist_ok=True)
    sh(
        f'poetry export --no-interaction --only main --without-hashes -f requirements.txt -o "{requirements}"',
        root,
    )
    wanted = for_target(requirements.read_text(encoding="utf-8"))
    requirements.write_text(wanted, encoding="utf-8")
    install(f'{pip} -r "{requirements}"', root)

    if poetry.get("package-mode", True):
        dist = root / ".ap-build" / "dist"
        shutil.rmtree(dist, ignore_errors=True)
        sh(f'poetry build --no-interaction -f wheel -o "{dist}"', root)
        wheels = " ".join(f'"{wheel}"' for wheel in sorted(dist.glob("*.whl")))

        if not wheels:
            raise SystemExit(f"ap-build package: poetry build left no wheel in {dist}")

        install(f"{pip} --no-deps {wheels}", root)
    else:
        copy_sources(root, artifacts, {"pyproject.toml", "poetry.lock"})

    verify_python(artifacts, wanted)
    write_start(root, artifacts)


def native_arch(language: str) -> None:
    """A language whose dependencies compile native code packages for this machine's arch, which `AP_ARCH` cannot change."""
    wanted = os.environ.get("AP_ARCH") or HOST_ARCH

    if wanted != HOST_ARCH:
        raise SystemExit(
            f"ap-build package: {language} dependencies with native code build for this {HOST_ARCH} machine, not AP_ARCH={wanted}: "
            f"deploy the function as {HOST_ARCH}, or package on a {wanted} machine"
        )

    print(f"ap-build package: {language} for {HOST_ARCH}", flush=True)


def package_node(root: Path, artifacts: Path) -> None:
    native_arch("node")
    sh(command(root, "install"), root)
    sh(command(root, "build"), root)
    sh("npm prune --omit=dev --no-audit --no-fund", root)

    for name in ("dist", "node_modules", "package.json"):
        copy_tree(root / name, artifacts / name)

    write_start(root, artifacts)


def package_go(root: Path, artifacts: Path) -> None:
    main = build_value(root, "main") or GO_MAIN
    sh(
        f'go build -ldflags="-s -w" -o "{artifacts / "bootstrap"}" {main}',
        root,
        {"GOOS": "linux", "GOARCH": GO_ARCH[ARCH], "CGO_ENABLED": "0"},
    )


def package_jvm(root: Path, artifacts: Path) -> None:
    sh(command(root, "build"), root)
    chosen = build_value(root, "jar")

    if chosen:
        jar = root / chosen

        if not jar.is_file():
            raise SystemExit(f"ap-build package: [build] jar {chosen} does not exist")
    else:
        jars = sorted(
            p
            for p in (root / "target").glob("*.jar")
            if not p.name.endswith(("-sources.jar", "-javadoc.jar", "-tests.jar"))
        )

        if not jars:
            raise SystemExit(
                "ap-build package: mvn package produced no jar under target/"
            )

        if len(jars) > 1:
            names = ", ".join(p.name for p in jars)
            raise SystemExit(
                f"ap-build package: target/ holds {len(jars)} jars ({names}); name the one to ship with [build] jar"
            )

        jar = jars[0]

    shutil.copy2(jar, artifacts / "app.jar")
    write_start(root, artifacts)


def package_ruby(root: Path, artifacts: Path) -> None:
    native_arch("ruby")
    env = {
        "BUNDLE_PATH": "vendor/bundle",
        "BUNDLE_WITHOUT": "development:test",
        "BUNDLE_DEPLOYMENT": "false",
        "BUNDLE_FROZEN": "false",
    }
    sh("bundle install --quiet", root, env)
    copy_sources(root, artifacts, {".bundle"})
    copy_tree(root / "Gemfile.lock", artifacts / "Gemfile.lock")
    copy_tree(root / "vendor" / "bundle", artifacts / "vendor" / "bundle")

    bundle = artifacts / ".bundle"
    bundle.mkdir(exist_ok=True)
    (bundle / "config").write_text(
        'BUNDLE_PATH: "vendor/bundle"\nBUNDLE_WITHOUT: "development:test"\n'
    )
    write_start(root, artifacts)


LARAVEL_ENV = (
    'export LARAVEL_STORAGE_PATH="${LARAVEL_STORAGE_PATH:-/tmp/storage}"\n'
    'mkdir -p "$LARAVEL_STORAGE_PATH/framework/cache/data" "$LARAVEL_STORAGE_PATH/framework/sessions" '
    '"$LARAVEL_STORAGE_PATH/framework/views" "$LARAVEL_STORAGE_PATH/logs" /tmp/bootstrap-cache\n'
    'export APP_SERVICES_CACHE="${APP_SERVICES_CACHE:-/tmp/bootstrap-cache/services.php}"\n'
    'export APP_PACKAGES_CACHE="${APP_PACKAGES_CACHE:-/tmp/bootstrap-cache/packages.php}"\n'
    'export APP_CONFIG_CACHE="${APP_CONFIG_CACHE:-/tmp/bootstrap-cache/config.php}"\n'
    'export APP_ROUTES_CACHE="${APP_ROUTES_CACHE:-/tmp/bootstrap-cache/routes-v7.php}"\n'
    'export APP_EVENTS_CACHE="${APP_EVENTS_CACHE:-/tmp/bootstrap-cache/events.php}"\n'
    'export LOG_CHANNEL="${LOG_CHANNEL:-stderr}" DB_DATABASE="${DB_DATABASE:-/tmp/database.sqlite}"\n'
    'touch "$DB_DATABASE"\n'
    "php artisan migrate --force --no-interaction >&2\n"
)
SLIM_ENV = 'export DATABASE_PATH="${DATABASE_PATH:-/tmp/app.sqlite}"\n'


def package_php(root: Path, artifacts: Path) -> None:
    """The app with its production vendor/ under app/ (Laravel has its own bootstrap/), the static PHP for the target arch as bin/php, and `bootstrap` serving public/ with `php -S`. Writable paths point at /tmp: Lambda's file system is read-only."""
    sh(
        f"{composer()} install --no-dev --no-interaction --prefer-dist --optimize-autoloader",
        root,
    )
    app = artifacts / "app"
    copy_sources(root, app)
    copy_tree(root / "vendor", app / "vendor")
    copy_tree(root / "composer.lock", app / "composer.lock")

    binary = artifacts / "bin" / "php"
    binary.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(static_php(ARCH), binary)

    env = 'export PATH="$PWD/bin:$PATH"\ncd app\n'
    env += LARAVEL_ENV if (root / "artisan").is_file() else SLIM_ENV
    write_start(root, artifacts, "bootstrap", env=env)


def rust_binary(root: Path) -> str:
    chosen = build_value(root, "bin")

    if chosen:
        return str(chosen)

    metadata = json.loads(
        subprocess.run(
            ["cargo", "metadata", "--no-deps", "--format-version", "1"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    bins = [
        target["name"]
        for package in metadata["packages"]
        for target in package["targets"]
        if "bin" in target["kind"]
    ]

    if len(bins) != 1:
        raise SystemExit(
            f"ap-build package: cargo has {len(bins)} binaries ({', '.join(bins) or 'none'}); name the one to ship with [build] bin"
        )

    return bins[0]


def package_rust(root: Path, artifacts: Path) -> None:
    """One static musl binary named `bootstrap`; cargo-zigbuild cross-links when it is installed."""
    target = RUST_TARGET[ARCH]
    binary = rust_binary(root)

    if shutil.which("rustup"):
        sh(f"rustup target add {target}", root)

    cargo = "cargo zigbuild" if shutil.which("cargo-zigbuild") else "cargo build"
    sh(f"{cargo} --release --locked --target {target} --bin {binary}", root)
    shutil.copy2(root / "target" / target / "release" / binary, artifacts / "bootstrap")


def dotnet_project(root: Path) -> Path:
    chosen = build_value(root, "project")

    if chosen:
        project = root / chosen

        if not project.is_file():
            raise SystemExit(
                f"ap-build package: [build] project {chosen} does not exist"
            )

        return project

    webs = sorted(
        p
        for p in root.rglob("*.csproj")
        if not ({"tests", "test", "bin", "obj"} & set(p.relative_to(root).parts))
        and "Microsoft.NET.Sdk.Web" in p.read_text(encoding="utf-8")
    )

    if len(webs) != 1:
        names = ", ".join(str(p.relative_to(root)) for p in webs) or "none"
        raise SystemExit(
            f"ap-build package: {len(webs)} web projects ({names}); name the one to ship with [build] project"
        )

    return webs[0]


def assembly_of(project: Path) -> str:
    text = project.read_text(encoding="utf-8")
    start = text.find("<AssemblyName>")

    if start == -1:
        return project.stem

    return text[start + len("<AssemblyName>") : text.index("</AssemblyName>")].strip()


def package_csharp(root: Path, artifacts: Path) -> None:
    """A self-contained `dotnet publish` for the target arch — no .NET runtime on the host — and `bootstrap` running its executable."""
    project = dotnet_project(root)
    sh(
        f'dotnet publish "{project}" -c Release -r {DOTNET_RID[ARCH]} --self-contained true '
        f'-p:PublishReadyToRun=false -p:RestoreLockedMode=false -o "{artifacts}"',
        root,
    )
    write_start(
        root,
        artifacts,
        "bootstrap",
        line=f"./{assembly_of(project)}",
        env='export DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="${DOTNET_SYSTEM_GLOBALIZATION_INVARIANT:-1}"\n',
    )


PACKAGERS = {
    "python": package_python,
    "node": package_node,
    "go": package_go,
    "java": package_jvm,
    "kotlin": package_jvm,
    "ruby": package_ruby,
    "php": package_php,
    "rust": package_rust,
    "csharp": package_csharp,
}


def sam_build(root: Path) -> None:
    """`.aws-sam/build` as `sam build` leaves it for `sam deploy` and `sam local`: the Makefile's one `build-<Function>` target packaged under `<Function>/`, and template.yaml with its `CodeUri: .` pointing there."""
    makefile = root / "Makefile"
    functions = (
        re.findall(r"^build-(\w+):", makefile.read_text(encoding="utf-8"), re.M)
        if makefile.is_file()
        else []
    )

    if len(functions) != 1:
        raise SystemExit(
            f"ap-build {SAM_BUILD}: the Makefile needs one build-<Function> target, found {len(functions)}"
        )

    function = functions[0]
    template, count = re.subn(
        r"^(\s*CodeUri:\s*)\.\s*$",
        rf"\g<1>{function}",
        (root / "template.yaml").read_text(encoding="utf-8"),
        flags=re.M,
    )

    if count != 1:
        raise SystemExit(
            f"ap-build {SAM_BUILD}: template.yaml needs one `CodeUri: .`, found {count}"
        )

    build = root / ".aws-sam" / "build"
    shutil.rmtree(build, ignore_errors=True)
    print(f"ap-build {SAM_BUILD} -> {build / function}", flush=True)
    package(root, build / function)
    (build / "template.yaml").write_text(template, encoding="utf-8")


def run(root: Path, verb: str) -> int:
    if verb == SAM_BUILD:
        sam_build(root)

        return 0

    if verb not in VERBS:
        raise SystemExit(
            f"ap-build: unknown verb {verb!r}; one of {', '.join((*VERBS, SAM_BUILD))}"
        )

    if verb == "package":
        artifacts = Path(
            os.environ.get("AP_ARTIFACTS") or root / ".ap-build" / "package"
        )
        print(f"ap-build package → {artifacts}", flush=True)
        package(root, artifacts)

        return 0

    line = command(root, verb)

    if not line:
        print(f"ap-build {verb}: nothing to do")

        return 0

    print(f"ap-build {verb}: {line}", flush=True)

    return shell(line, root)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    if not args or args[0] in ("-h", "--help"):
        print(f"usage: ap-build <{'|'.join((*VERBS, SAM_BUILD))}> [more verbs]")

        return 0 if args else 2

    for verb in args:
        code = run(Path.cwd(), verb)

        if code != 0:
            return code

    return 0


if __name__ == "__main__":
    sys.exit(main())
