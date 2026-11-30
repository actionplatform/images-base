import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ap_build  # noqa: E402
from ap_build import (  # noqa: E402
    DEFAULTS,
    GO_ARCH,
    LANGUAGES,
    PACKAGERS,
    VERBS,
    command,
    main,
    package,
)


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def write(self, text: str) -> None:
        (self.root / "platform.toml").write_text(text)

    def test_the_project_wins_over_the_language_default(self):
        self.write('[project]\nlanguage = "node"\n\n[build]\ntest = "vitest run"\n')

        self.assertEqual(command(self.root, "test"), "vitest run")
        self.assertEqual(command(self.root, "build"), "npm run build")

    def test_the_environment_stands_in_for_a_missing_file(self):
        values = {"AP_LANGUAGE": "node", "AP_BUILD_START": "node server.js"}

        with mock.patch.dict(os.environ, values):
            self.assertEqual(command(self.root, "start"), "node server.js")
            self.assertEqual(command(self.root, "build"), "npm run build")

    def test_the_file_wins_over_the_environment(self):
        self.write('[project]\nlanguage = "node"\n\n[build]\ntest = "vitest run"\n')
        values = {"AP_LANGUAGE": "go", "AP_BUILD_TEST": "exit 1"}

        with mock.patch.dict(os.environ, values):
            self.assertEqual(command(self.root, "test"), "vitest run")
            self.assertEqual(command(self.root, "build"), "npm run build")

    def test_every_language_answers_every_verb(self):
        for language in LANGUAGES:
            self.write(f'[project]\nlanguage = "{language}"\n')

            for verb in VERBS:
                command(self.root, verb)

    def test_an_unknown_language_without_build_section_is_refused(self):
        self.write('[project]\nlanguage = "cobol"\n')

        with self.assertRaises(SystemExit):
            command(self.root, "test")

    def test_package_runs_the_project_recipe_from_the_cli(self):
        self.write(
            '[project]\nlanguage = "go"\n\n[build]\npackage = "echo built > \\"$AP_ARTIFACTS/marker\\""\n'
        )
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)

        self.assertEqual(main(["package"]), 0)
        self.assertEqual(
            (self.root / ".ap-build" / "package" / "marker").read_text().strip(),
            "built",
        )

    def test_an_empty_verb_is_a_no_op(self):
        self.write('[project]\nlanguage = "python"\n')
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)

        self.assertEqual(main(["build"]), 0)

    def test_the_cli_reports_a_failing_command(self):
        self.write('[project]\nlanguage = "go"\n\n[build]\ntest = "exit 3"\n')
        result = subprocess.run(
            [sys.executable, "-m", "ap_build", "test"],
            cwd=self.root,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
            check=False,
        )

        self.assertEqual(result.returncode, 3)
        self.assertIn("ap-build test: exit 3", result.stdout)


class PackageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_a_project_recipe_runs_and_gets_a_start_script(self):
        (self.root / "platform.toml").write_text(
            '[project]\nlanguage = "node"\n\n[build]\npackage = "echo built > \\"$AP_ARTIFACTS/marker\\""\nstart = "node server.js"\n'
        )
        artifacts = self.root / "out"

        package(self.root, artifacts)

        self.assertEqual((artifacts / "marker").read_text().strip(), "built")
        script = (artifacts / "run.sh").read_text()
        self.assertIn("exec node server.js", script)
        self.assertTrue(os.access(artifacts / "run.sh", os.X_OK))

    def test_every_language_has_a_start_and_a_packager(self):
        for language in LANGUAGES:
            self.assertIn("start", DEFAULTS[language])
            self.assertIn(language, PACKAGERS)

    def test_go_package_builds_bootstrap(self):
        if not shutil.which("go"):
            self.skipTest("go not installed")

        (self.root / "platform.toml").write_text('[project]\nlanguage = "go"\n')
        (self.root / "go.mod").write_text("module example.com/app\n\ngo 1.22\n")
        main = self.root / "cmd" / "server"
        main.mkdir(parents=True)
        (main / "main.go").write_text("package main\n\nfunc main() {}\n")

        package(self.root, self.root / "out")

        self.assertTrue((self.root / "out" / "bootstrap").exists())

    def test_go_arch_names_what_go_build_accepts(self):
        self.assertEqual(GO_ARCH, {"arm64": "arm64", "x86_64": "amd64"})

    def native(self, language: str, arch: str | None) -> list[str]:
        (self.root / "platform.toml").write_text(
            f'[project]\nlanguage = "{language}"\n'
        )
        ran: list[str] = []
        original = ap_build.sh
        ap_build.sh = lambda command, cwd, env=None: ran.append(command)
        self.addCleanup(setattr, ap_build, "sh", original)
        env = {k: v for k, v in os.environ.items() if k != "AP_ARCH"}

        if arch is not None:
            env["AP_ARCH"] = arch

        with mock.patch.dict(os.environ, env, clear=True):
            package(self.root, self.root / "out")

        return ran

    def test_ruby_and_node_package_for_the_host_arch(self):
        for language in ("ruby", "node"):
            for arch in (None, ap_build.HOST_ARCH):
                with self.subTest(language=language, arch=arch):
                    self.assertTrue(self.native(language, arch))

    def test_ruby_and_node_refuse_an_arch_other_than_the_host(self):
        other = "x86_64" if ap_build.HOST_ARCH == "arm64" else "arm64"

        for language in ("ruby", "node"):
            with (
                self.subTest(language=language),
                self.assertRaisesRegex(SystemExit, f"AP_ARCH={other}"),
            ):
                self.native(language, other)

    def test_ruby_package_carries_the_installed_gems(self):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "ruby"\n')
        (self.root / "Gemfile").write_text('source "https://rubygems.org"\n')
        (self.root / "Gemfile.lock").write_text("GEM\n")
        (self.root / "app.rb").write_text("puts 1\n")

        def bundle(command, cwd, env=None):
            gem = cwd / "vendor" / "bundle" / "ruby" / "3.3.0" / "gems" / "rack-3.0"
            gem.mkdir(parents=True)
            (gem / "rack.rb").write_text("")

        original = ap_build.sh
        ap_build.sh = bundle
        self.addCleanup(setattr, ap_build, "sh", original)

        package(self.root, self.root / "out")

        self.assertTrue(
            (self.root / "out/vendor/bundle/ruby/3.3.0/gems/rack-3.0/rack.rb").exists()
        )
        self.assertTrue((self.root / "out" / "app.rb").exists())

    def test_a_python_package_installs_the_lock_then_the_wheel_without_deps(self):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "python"\n')
        (self.root / "pyproject.toml").write_text('[tool.poetry]\nname = "app"\n')
        ran = []

        def record(command, cwd, env=None):
            ran.append(command)

            if command.startswith("poetry export"):
                (self.root / ".ap-build" / "requirements.txt").write_text("")

            if command.startswith("poetry build"):
                dist = self.root / ".ap-build" / "dist"
                dist.mkdir(parents=True, exist_ok=True)
                (dist / "app-0.1.0-py3-none-any.whl").write_text("")

        original = ap_build.sh
        ap_build.sh = record
        self.addCleanup(setattr, ap_build, "sh", original)
        installer = ap_build.install
        ap_build.install = record
        self.addCleanup(setattr, ap_build, "install", installer)

        package(self.root, self.root / "out")

        export = next(i for i, c in enumerate(ran) if c.startswith("poetry export"))
        wheel = next(i for i, c in enumerate(ran) if c.endswith('-none-any.whl"'))
        self.assertIn("--platform manylinux_2_28_aarch64", ran[wheel])
        self.assertIn("--platform manylinux2014_aarch64", ran[wheel])
        self.assertLess(export, wheel)
        self.assertIn("--no-deps", ran[wheel])

    def test_a_python_build_without_a_wheel_stops(self):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "python"\n')
        (self.root / "pyproject.toml").write_text('[tool.poetry]\nname = "app"\n')
        original = ap_build.sh
        ap_build.sh = lambda command, cwd, env=None: (
            self.root / ".ap-build" / "requirements.txt"
        ).write_text("")
        self.addCleanup(setattr, ap_build, "sh", original)
        installer = ap_build.install
        ap_build.install = lambda command, cwd: None
        self.addCleanup(setattr, ap_build, "install", installer)

        with self.assertRaises(SystemExit):
            package(self.root, self.root / "out")

    def test_the_start_script_has_unix_line_endings(self):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "go"\n')

        script = ap_build.write_start(self.root, self.root, line="./bootstrap")

        self.assertNotIn(b"\r", script.read_bytes())

    def test_node_installs_from_the_lock_when_there_is_one(self):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "node"\n')

        self.assertEqual(
            command(self.root, "install"), "npm install --no-audit --no-fund"
        )

        (self.root / "package-lock.json").write_text("{}")

        self.assertEqual(command(self.root, "install"), "npm ci --no-audit --no-fund")

    def test_go_cross_compiles_through_the_environment(self):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "go"\n')
        ran = []
        original = ap_build.sh
        ap_build.sh = lambda command, cwd, env=None: ran.append((command, env))
        self.addCleanup(setattr, ap_build, "sh", original)

        package(self.root, self.root / "out")

        line, env = ran[0]
        self.assertTrue(line.startswith("go build "))
        self.assertEqual(env["GOOS"], "linux")
        self.assertEqual(env["GOARCH"], GO_ARCH[ap_build.ARCH])
        self.assertEqual(env["CGO_ENABLED"], "0")

    def jvm(self, *jars, chosen=None):
        build = f'\n[build]\njar = "{chosen}"\n' if chosen else ""
        (self.root / "platform.toml").write_text(
            f'[project]\nlanguage = "java"\n{build}'
        )
        (self.root / "target").mkdir()

        for name in jars:
            (self.root / "target" / name).write_text(name)

        original = ap_build.sh
        ap_build.sh = lambda command, cwd, env=None: None
        self.addCleanup(setattr, ap_build, "sh", original)

    def test_two_jars_without_a_choice_stop_the_package(self):
        self.jvm("app-1.0.jar", "app-1.0-all.jar", "app-1.0-sources.jar")

        with self.assertRaises(SystemExit) as caught:
            package(self.root, self.root / "out")

        self.assertIn("app-1.0-all.jar, app-1.0.jar", str(caught.exception))

    def test_build_jar_names_the_one_shipped(self):
        self.jvm("app-1.0.jar", "app-1.0-all.jar", chosen="target/app-1.0-all.jar")

        package(self.root, self.root / "out")

        self.assertEqual((self.root / "out" / "app.jar").read_text(), "app-1.0-all.jar")

    def test_the_environment_names_the_jar_without_a_file(self):
        self.jvm("app-1.0.jar", "app-1.0-all.jar")
        (self.root / "platform.toml").unlink()
        values = {"AP_LANGUAGE": "java", "AP_BUILD_JAR": "target/app-1.0-all.jar"}

        with mock.patch.dict(os.environ, values):
            package(self.root, self.root / "out")

        self.assertEqual((self.root / "out" / "app.jar").read_text(), "app-1.0-all.jar")

    def test_a_single_jar_is_shipped(self):
        self.jvm("app-1.0.jar", "app-1.0-sources.jar")

        package(self.root, self.root / "out")

        self.assertEqual((self.root / "out" / "app.jar").read_text(), "app-1.0.jar")


class PolyglotPackageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name) / "app"
        self.root.mkdir()
        self.out = Path(self.tmp.name) / "out"
        self.addCleanup(self.tmp.cleanup)
        self.ran = []
        original = ap_build.sh
        ap_build.sh = lambda command, cwd, env=None: self.ran.append(command)
        self.addCleanup(setattr, ap_build, "sh", original)

    def php(self, *files):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "php"\n')
        (self.root / "public").mkdir()
        (self.root / "public" / "index.php").write_text("<?php\n")
        (self.root / "vendor").mkdir()
        (self.root / "vendor" / "autoload.php").write_text("<?php\n")

        for name in files:
            (self.root / name).write_text("")

        binary = self.root / "static-php"
        binary.write_text("php")
        for name, value in (
            ("static_php", lambda arch: binary),
            ("composer", lambda: "composer"),
        ):
            original = getattr(ap_build, name)
            setattr(ap_build, name, value)
            self.addCleanup(setattr, ap_build, name, original)

    def test_php_ships_the_app_vendor_and_a_php_binary_behind_bootstrap(self):
        self.php("composer.json")
        out = self.out

        package(self.root, out)

        self.assertTrue((out / "app" / "public" / "index.php").exists())
        self.assertTrue((out / "app" / "vendor" / "autoload.php").exists())
        self.assertEqual((out / "bin" / "php").read_text(), "php")
        script = (out / "bootstrap").read_text()
        self.assertIn("exec php -S 0.0.0.0:${PORT:-8080} -t public", script)
        self.assertIn("DATABASE_PATH", script)
        self.assertNotIn("artisan", script)
        self.assertTrue(os.access(out / "bootstrap", os.X_OK))
        self.assertIn("--no-dev", self.ran[0])

    def test_laravel_runs_its_migrations_with_writable_paths_under_tmp(self):
        self.php("artisan")

        package(self.root, self.out)

        script = (self.out / "bootstrap").read_text()
        self.assertIn("LARAVEL_STORAGE_PATH", script)
        self.assertIn("php artisan migrate --force", script)

    def test_rust_builds_the_one_binary_for_musl_as_bootstrap(self):
        (self.root / "platform.toml").write_text(
            '[project]\nlanguage = "rust"\n\n[build]\nbin = "server"\n'
        )
        release = self.root / "target" / ap_build.RUST_TARGET[ap_build.ARCH] / "release"
        release.mkdir(parents=True)
        (release / "server").write_text("elf")

        package(self.root, self.out)

        self.assertEqual((self.out / "bootstrap").read_text(), "elf")
        build = next(c for c in self.ran if "--release" in c)
        self.assertIn(f"--target {ap_build.RUST_TARGET[ap_build.ARCH]}", build)
        self.assertIn("--bin server", build)

    def test_csharp_publishes_the_web_project_self_contained(self):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "csharp"\n')
        web = self.root / "src" / "App"
        web.mkdir(parents=True)
        (web / "App.csproj").write_text(
            '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup>'
            "<AssemblyName>Api</AssemblyName></PropertyGroup></Project>"
        )
        tests = self.root / "tests" / "App.Tests"
        tests.mkdir(parents=True)
        (tests / "App.Tests.csproj").write_text(
            '<Project Sdk="Microsoft.NET.Sdk.Web" />'
        )

        package(self.root, self.out)

        self.assertIn("App.csproj", self.ran[0])
        self.assertIn(f"-r {ap_build.DOTNET_RID[ap_build.ARCH]}", self.ran[0])
        self.assertIn("--self-contained true", self.ran[0])
        self.assertIn("exec ./Api", (self.out / "bootstrap").read_text())

    def test_the_environment_names_what_to_build_without_a_file(self):
        (self.root / "Api.csproj").write_text("<Project />")
        values = {
            "AP_BUILD_MAIN": "./cmd/api",
            "AP_BUILD_BIN": "worker",
            "AP_BUILD_PROJECT": "Api.csproj",
        }

        with mock.patch.dict(os.environ, values):
            ap_build.package_go(self.root, self.out)

            self.assertTrue(self.ran[-1].endswith(" ./cmd/api"))
            self.assertEqual(ap_build.rust_binary(self.root), "worker")
            self.assertEqual(
                ap_build.dotnet_project(self.root), self.root / "Api.csproj"
            )

    def test_csharp_with_two_web_projects_asks_for_one(self):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "csharp"\n')

        for name in ("A", "B"):
            (self.root / name).mkdir()
            (self.root / name / f"{name}.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk.Web" />'
            )

        with self.assertRaises(SystemExit):
            package(self.root, self.out)


STUB_POETRY = (
    "#!/bin/sh\n"
    'while [ $# -gt 0 ]; do [ "$1" = -o ] && out=$2; shift; done\n'
    '[ -n "$out" ] && echo "no-such-package-zz==9.9.9" > "$out"\n'
    "exit 0\n"
)


@unittest.skipIf(sys.platform == "win32", "needs a POSIX sh")
class FailingInstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "app"
        bin_dir = Path(self.tmp.name) / "bin"
        self.root.mkdir()
        bin_dir.mkdir()
        poetry = bin_dir / "poetry"
        poetry.write_text(STUB_POETRY)
        poetry.chmod(0o755)
        (self.root / "platform.toml").write_text('[project]\nlanguage = "python"\n')
        (self.root / "pyproject.toml").write_text(
            '[tool.poetry]\nname = "app"\npackage-mode = false\n'
        )
        self.vars = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
            "PIP_NO_INDEX": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        }

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "ap_build", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            env=self.vars,
            check=False,
        )

    def test_package_fails_with_the_pip_error(self):
        result = self.run_cli("package")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the dependency install failed", result.stderr)
        self.assertIn("No matching distribution found", result.stderr)

    def test_sam_build_fails_with_the_pip_error(self):
        (self.root / "Makefile").write_text("build-ApiFunction:\n\ttrue\n")
        (self.root / "template.yaml").write_text(
            "Resources:\n  ApiFunction:\n    Properties:\n      CodeUri: .\n"
        )

        result = self.run_cli("sam-build")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No matching distribution found", result.stderr)

    @unittest.skipUnless(shutil.which("make"), "needs make")
    def test_the_makefile_recipe_fails_when_pip_fails(self):
        (self.root / "Makefile").write_text(
            f'build-ApiFunction:\n\tAP_ARTIFACTS="$(ARTIFACTS_DIR)" "{sys.executable}" -m ap_build package\n'
        )

        result = subprocess.run(
            ["make", "build-ApiFunction", f"ARTIFACTS_DIR={self.root / 'out'}"],
            cwd=self.root,
            capture_output=True,
            text=True,
            env=self.vars,
            check=False,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No matching distribution found", result.stderr)


class TargetRequirementsTest(unittest.TestCase):
    def setUp(self):
        for name, value in (("PY_VERSION", "3.14"), ("ARCH", "arm64")):
            original = getattr(ap_build, name)
            setattr(ap_build, name, value)
            self.addCleanup(setattr, ap_build, name, original)

    def test_markers_are_judged_for_the_target_not_the_build_host(self):
        exported = (
            'fastapi==0.1 ; python_version >= "3.13" and python_version < "4.0"\n'
            'old==1.0 ; python_version < "3.9"\n'
            'colorama==0.4 ; sys_platform == "win32"\n'
            'uvloop==0.2 ; sys_platform != "win32"\n'
            "plain==2.0\n"
        )

        self.assertEqual(
            ap_build.for_target(exported),
            "fastapi==0.1\nuvloop==0.2\nplain==2.0\n",
        )

    def test_the_machine_of_the_target_decides_its_markers(self):
        line = 'only-arm==1 ; platform_machine == "aarch64"\n'

        self.assertEqual(ap_build.for_target(line), "only-arm==1\n")

        ap_build.ARCH = "x86_64"

        self.assertEqual(ap_build.for_target(line), "\n")

    def test_pip_gets_the_requirements_without_markers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "platform.toml").write_text('[project]\nlanguage = "python"\n')
            (root / "pyproject.toml").write_text(
                '[tool.poetry]\nname = "app"\npackage-mode = false\n'
            )
            seen = []

            def export(command, cwd, env=None):
                requirements = root / ".ap-build" / "requirements.txt"
                requirements.write_text('uvicorn==0.34 ; python_version >= "3.13"\n')

            def install(command, cwd):
                seen.append((root / ".ap-build" / "requirements.txt").read_text())

            originals = ap_build.sh, ap_build.install
            ap_build.sh, ap_build.install = export, install
            self.addCleanup(setattr, ap_build, "sh", originals[0])
            self.addCleanup(setattr, ap_build, "install", originals[1])
            verifier = ap_build.verify_python
            ap_build.verify_python = lambda artifacts, requirements: None
            self.addCleanup(setattr, ap_build, "verify_python", verifier)

            ap_build.package_python(root, root / "out")

            self.assertEqual(seen, ["uvicorn==0.34\n"])


class VerifyPythonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)

    def install(self, dist: str, size: int = 40 * 1024) -> None:
        folder = self.out / f"{dist}.dist-info"
        folder.mkdir()
        (self.out / f"{dist.split('-', maxsplit=1)[0]}.py").write_bytes(b"x" * size)

    def test_a_package_with_every_requirement_passes(self):
        self.install("fastapi-0.1")
        self.install("pydantic_core-2.0")

        ap_build.verify_python(self.out, "fastapi==0.1\npydantic-core==2.0\n")

    def test_a_package_without_its_dependencies_fails_naming_them(self):
        (self.out / "app.py").write_text("print()")

        with self.assertRaises(SystemExit) as caught:
            ap_build.verify_python(self.out, "uvicorn[standard]==0.3\nfastapi==0.1\n")

        self.assertIn("missing: uvicorn, fastapi", str(caught.exception))

    def test_one_missing_requirement_fails(self):
        self.install("fastapi-0.1")

        with self.assertRaises(SystemExit) as caught:
            ap_build.verify_python(self.out, "fastapi==0.1\nuvicorn==0.3\n")

        self.assertIn("missing: uvicorn", str(caught.exception))

    def test_a_package_too_small_for_its_requirements_fails(self):
        self.install("fastapi-0.1", size=10)

        with self.assertRaises(SystemExit) as caught:
            ap_build.verify_python(self.out, "fastapi==0.1\n")

        self.assertIn("bytes", str(caught.exception))

    def test_no_requirements_means_nothing_to_verify(self):
        ap_build.verify_python(self.out, "")

    def test_a_build_whose_install_left_nothing_stops_before_the_start_script(self):
        root = self.out / "app"
        root.mkdir()
        (root / "platform.toml").write_text('[project]\nlanguage = "python"\n')
        (root / "pyproject.toml").write_text(
            '[tool.poetry]\nname = "app"\npackage-mode = false\n'
        )

        def export(command, cwd, env=None):
            (root / ".ap-build" / "requirements.txt").write_text("uvicorn==0.34\n")

        originals = ap_build.sh, ap_build.install
        ap_build.sh, ap_build.install = export, lambda command, cwd: None
        self.addCleanup(setattr, ap_build, "sh", originals[0])
        self.addCleanup(setattr, ap_build, "install", originals[1])

        with self.assertRaises(SystemExit):
            ap_build.package_python(root, root / "out")

        self.assertFalse((root / "out" / "run.sh").exists())


class PipPlatformsTest(unittest.TestCase):
    def test_arm64_resolves_manylinux_2_28_and_2014(self):
        ap_build.ARCH = "arm64"
        self.addCleanup(setattr, ap_build, "ARCH", "arm64")

        self.assertEqual(
            ap_build.pip_platforms(),
            "--platform manylinux_2_28_aarch64 --platform manylinux2014_aarch64",
        )

    def test_x86_64_resolves_the_same_two_generations(self):
        ap_build.ARCH = "x86_64"
        self.addCleanup(setattr, ap_build, "ARCH", "arm64")

        self.assertEqual(
            ap_build.pip_platforms(),
            "--platform manylinux_2_28_x86_64 --platform manylinux2014_x86_64",
        )


class ShellTest(unittest.TestCase):
    def test_a_line_runs_in_sh_when_there_is_one(self):
        calls = []
        original = ap_build.subprocess.run

        def fake(args, **kwargs):
            calls.append((args, kwargs))
            return subprocess.CompletedProcess(args, 0)

        ap_build.subprocess.run = fake
        self.addCleanup(setattr, ap_build.subprocess, "run", original)
        which = ap_build.shutil.which
        self.addCleanup(setattr, ap_build.shutil, "which", which)

        ap_build.shutil.which = lambda name: "/bin/sh"
        ap_build.shell("echo hi", Path.cwd())
        ap_build.shutil.which = lambda name: None
        ap_build.shell("echo hi", Path.cwd())

        self.assertEqual(calls[0][0], ["sh", "-c", "echo hi"])
        self.assertEqual(calls[1][0], "echo hi")
        self.assertTrue(calls[1][1]["shell"])


class SamBuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        (self.root / "platform.toml").write_text(
            '[project]\nlanguage = "node"\n\n[build]\npackage = "echo built"\nstart = "node server.js"\n'
        )
        (self.root / "Makefile").write_text(
            'build-ApiFunction:\n\tAP_ARTIFACTS="$(ARTIFACTS_DIR)" ap-build package\n'
        )
        (self.root / "template.yaml").write_text(
            "Description: demo \u2014 node\nResources:\n  ApiFunction:\n    Properties:\n      CodeUri: .\n      Handler: run.sh\n",
            encoding="utf-8",
        )
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)

    def test_it_leaves_what_sam_build_would(self):
        stale = self.root / ".aws-sam" / "build" / "Old"
        stale.mkdir(parents=True)

        self.assertEqual(main([ap_build.SAM_BUILD]), 0)

        build = self.root / ".aws-sam" / "build"
        self.assertTrue((build / "ApiFunction" / "run.sh").is_file())
        self.assertFalse(stale.exists())
        template = (build / "template.yaml").read_text(encoding="utf-8")
        self.assertIn("CodeUri: ApiFunction\n", template)
        self.assertIn("demo \u2014 node", template)

    def test_a_makefile_without_one_target_is_refused(self):
        (self.root / "Makefile").write_text("build-A:\n\ttrue\nbuild-B:\n\ttrue\n")

        with self.assertRaises(SystemExit) as caught:
            main([ap_build.SAM_BUILD])

        self.assertIn("found 2", str(caught.exception))
