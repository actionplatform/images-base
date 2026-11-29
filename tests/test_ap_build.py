import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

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
        original = ap_build.sh
        ap_build.sh = lambda command, cwd, env=None: ran.append(command)
        self.addCleanup(setattr, ap_build, "sh", original)

        package(self.root, self.root / "out")

        export = next(i for i, c in enumerate(ran) if c.startswith("poetry export"))
        wheel = next(i for i, c in enumerate(ran) if c.endswith("/*.whl"))
        self.assertLess(export, wheel)
        self.assertIn("--no-deps", ran[wheel])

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

    def test_csharp_with_two_web_projects_asks_for_one(self):
        (self.root / "platform.toml").write_text('[project]\nlanguage = "csharp"\n')

        for name in ("A", "B"):
            (self.root / name).mkdir()
            (self.root / name / f"{name}.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk.Web" />'
            )

        with self.assertRaises(SystemExit):
            package(self.root, self.out)
