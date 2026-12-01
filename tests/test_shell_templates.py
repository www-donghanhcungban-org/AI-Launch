"""Run the Bash templates extracted from the shipping C# source on Linux.

These checks validate command/path handling; they do not claim to execute the
Windows binary, compile C#, or validate Windows Terminal/COM integration.
Run: python3 -m unittest discover -s tests -p 'test_shell_templates.py' -v
"""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / "backend" / "Platform.cs").read_text()
STRING = re.compile(r'"(?:\\.|[^"\\])*"')


def method(name):
    match = re.search(r"public static string " + name + r"\([^\n]*\)\s*\{(.*?)^        \}", SOURCE, re.S | re.M)
    if not match:
        raise AssertionError("Missing source method " + name)
    return match.group(1)


def expression_after(body, needle, occurrence=0):
    starts = list(re.finditer(needle, body))
    start = starts[occurrence].end()
    index = start
    parts = []
    while index < len(body):
        if body.startswith("//", index):
            index = body.find("\n", index)
            continue
        if body[index] == '"':
            match = STRING.match(body, index)
            parts.append(match.group())
            index = match.end()
            continue
        if body[index] == ";":
            return "".join(parts)
        parts.append(body[index])
        index += 1
    raise AssertionError("Unterminated C# expression")


def evaluate(expression, environment):
    # Evaluate only the source's string concatenation DSL. User values are
    # objects in the environment, never inserted into the Python expression.
    scope = dict(environment)
    def literal(match):
        key = "_literal_" + str(len(scope))
        scope[key] = json.loads(match.group())
        return key
    expression = STRING.sub(literal, expression)
    expression = expression.replace(".Replace(", ".replace(")
    expression = expression.replace("??", "or")
    expression = re.sub(r"\btrue\b", "True", expression)
    expression = re.sub(r"\bfalse\b", "False", expression)
    expression = " ".join(expression.split())
    if not re.fullmatch(r"[A-Za-z0-9_.,()+ \-]*", expression):
        raise AssertionError("Unsupported C# expression: " + expression)
    return eval(expression, {"__builtins__": {}}, scope)


def shell_quote(value):
    return evaluate(expression_after(method("ShellQuote"), r"return\s+"), {"value": value})


def directory_script(path, pause=False):
    body = method("DirectoryScript")
    pause_match = re.search(r"string pause = pauseOnError \?\s*(" + STRING.pattern + r")", body)
    pause_text = json.loads(pause_match.group(1)) if pause else ""
    return evaluate(expression_after(body, r"return\s+"), {
        "path": path, "pause": pause_text, "ShellQuote": shell_quote,
    })


def launch_script(path, command, keep_open=False):
    body = method("BuildLaunchScript")
    environment = {
        "p": SimpleNamespace(path=path, name="Dự án; literal $(not-code)"),
        "c": SimpleNamespace(label="Custom", command=command),
        "encodedCommand": base64.b64encode(command.encode()).decode(),
        "DirectoryScript": directory_script, "ShellQuote": shell_quote,
    }
    initial = evaluate(expression_after(body, r"string script\s*=\s*"), environment)
    ending = evaluate(expression_after(body, r"script\s*\+=\s*", 0 if keep_open else 1), environment)
    return initial + ending


def clone_script(path, url="https://example.invalid/team/project.git"):
    return evaluate(expression_after(method("BuildCloneScript"), r"return\s+"), {
        "request": SimpleNamespace(path=str(path), url=url),
        "transport": "https",
        "ShellQuote": shell_quote,
    })


def bootstrap(script):
    environment = {
        "script": script,
        "Convert": SimpleNamespace(ToBase64String=lambda value: base64.b64encode(value).decode()),
        "Encoding": SimpleNamespace(UTF8=SimpleNamespace(GetBytes=lambda value: value.encode())),
    }
    return evaluate(expression_after(method("EncodedBashBootstrap"), r"return\s+"), environment)


def run(script, cwd, environment=None, stdin=""):
    return subprocess.run(["bash", "--noprofile", "--norc", "-c", bootstrap(script)],
        cwd=cwd, env=environment, input=stdin, text=True, capture_output=True, timeout=8)


class ShellTemplates(unittest.TestCase):
    def test_clone_preserves_literal_path_and_refuses_existing_directory(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            binaries = base / "bin"
            binaries.mkdir()
            git_log = base / "git-argv"
            git = binaries / "git"
            git.write_text("#!/bin/bash\nprintf '%s\\0' \"$@\" >> \"$AILAUNCH_TEST_GIT_LOG\"\n")
            git.chmod(0o755)
            environment = dict(os.environ, PATH=str(binaries) + os.pathsep + os.environ["PATH"],
                AILAUNCH_TEST_GIT_LOG=str(git_log), WSL_DISTRO_NAME="Ubuntu")
            destination = base / "projects" / "dự án's $(touch injected)"
            result = run(clone_script(destination), root, environment)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(str(destination), result.stdout.splitlines())
            self.assertTrue(destination.is_dir())
            self.assertFalse((base / "injected").exists())
            arguments = git_log.read_bytes().split(b"\0")
            self.assertIn(b"https://example.invalid/team/project.git", arguments)
            self.assertIn(os.fsencode(destination), arguments)

            git_log.unlink()
            existing = run(clone_script(destination), root, environment)
            self.assertNotEqual(existing.returncode, 0)
            self.assertFalse(git_log.exists(), "Git should never run against an existing directory")
            self.assertTrue(destination.is_dir())

    def test_literal_path_quotes_unicode_spaces_and_substitution(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "dự án's $(touch injected)"
            path.mkdir()
            result = run(launch_script(str(path), "pwd -P"), root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(str(path), result.stdout)
            self.assertFalse((Path(root) / "injected").exists())

    def test_missing_path_blocks_every_line(self):
        with tempfile.TemporaryDirectory() as root:
            marker = Path(root) / "must-not-run"
            command = "printf 'first line'\ntouch " + shell_quote(str(marker))
            result = run(launch_script(str(Path(root) / "missing"), command), root)
            self.assertEqual(result.returncode, 44)
            self.assertFalse(marker.exists())
            self.assertNotIn("first line", result.stdout)

    def test_home_expansion(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "project folder"
            path.mkdir()
            environment = dict(os.environ, HOME=root)
            result = run(directory_script("~/project folder") + "pwd -P\n", root, environment)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(path))

    def test_duplicate_home_uses_existing_corrected_directory(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root) / "home" / "liend"
            project = home / "X-Templates"
            project.mkdir(parents=True)
            bad_path = str(home) + str(home) + "/X-Templates"
            result = run(directory_script(bad_path) + "pwd -P\n", root, dict(os.environ, HOME=str(home)))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(project))
            self.assertIn("Duong dan bi lap HOME", result.stderr)

    def test_existing_nested_home_path_is_not_changed(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root) / "home" / "liend"
            nested = Path(str(home) + str(home) + "/X-Templates")
            nested.mkdir(parents=True)
            (home / "X-Templates").mkdir()
            result = run(directory_script(str(nested)) + "pwd -P\n", root, dict(os.environ, HOME=str(home)))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(nested))
            self.assertNotIn("Duong dan bi lap HOME", result.stderr)

    def test_duplicate_home_without_corrected_directory_still_fails(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root) / "home" / "liend"
            home.mkdir(parents=True)
            bad_path = str(home) + str(home) + "/missing"
            result = run(directory_script(bad_path), root, dict(os.environ, HOME=str(home)))
            self.assertEqual(result.returncode, 44)
            self.assertNotIn("Duong dan bi lap HOME", result.stderr)

    def test_multiline_here_document_unicode_and_semicolons(self):
        with tempfile.TemporaryDirectory() as root:
            command = "cat <<'TEXT'\nTiếng Việt ; $(literal data)\nTEXT\nprintf '%s\\n' \"second 'line'\"\n"
            result = run(launch_script(root, command), root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Tiếng Việt ; $(literal data)", result.stdout)
            self.assertIn("second 'line'", result.stdout)

    def test_command_exit_does_not_skip_wrapper(self):
        with tempfile.TemporaryDirectory() as root:
            result = run(launch_script(root, "exit 7"), root)
            self.assertEqual(result.returncode, 7)
            self.assertIn("ma loi 7", result.stderr)

    def test_aliases_inherit_from_existing_shell(self):
        with tempfile.TemporaryDirectory() as root:
            script = "shopt -s expand_aliases\nalias ailaunch_test_alias='printf ALIAS_OK'\n" + launch_script(root, "ailaunch_test_alias")
            result = run(script, root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("ALIAS_OK", result.stdout)

    def test_project_directory_is_not_intercepted_by_cd_alias(self):
        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / "project"
            project.mkdir()
            script = "shopt -s expand_aliases\nalias cd='printf CD_WAS_INTERCEPTED'\n" + launch_script(str(project), "pwd -P")
            result = run(script, root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(str(project), result.stdout)
            self.assertNotIn("CD_WAS_INTERCEPTED", result.stdout)

    def test_command_subshell_isolates_cwd(self):
        with tempfile.TemporaryDirectory() as root:
            # The real keepOpen branch starts an interactive shell. Replace only
            # that final shell with pwd to observe the wrapper's retained cwd.
            script = launch_script(root, "cd /; exit 0", keep_open=True)
            self.assertIn("exec bash -i\n", script)
            script = script.replace("exec bash -i\n", "pwd -P\n")
            result = run(script, root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip().splitlines()[-1], root)

    def test_windows_terminal_transport_has_no_statement_separators(self):
        script = launch_script("/path with 'quote'", "printf one; printf two\nexit 0")
        value = bootstrap(script)
        self.assertNotRegex(value, r"[;\r\n]")
        encoded = value.split(" ")[3]
        self.assertEqual(base64.b64decode(encoded).decode(), script)


if __name__ == "__main__":
    unittest.main()
