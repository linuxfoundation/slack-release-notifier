#!/usr/bin/env python3
#
# Copyright this project and its contributors
# SPDX-License-Identifier: Apache-2.0
#
# encoding=utf8

"""Verify action.yml passes untrusted inputs without shell interpolation."""

import json
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from main import main


REPO_ROOT = Path(__file__).resolve().parents[1]
ACTION_YML = REPO_ROOT / "action.yml"

UNTRUSTED_INPUTS = (
    "project_name",
    "project_logo",
    "release_version",
    "release_url",
    "release_notes",
    "slack_bot_token",
    "slack_channel",
)

INPUT_ENV_MAP = {
    "slack_bot_token": "SLACK_BOT_TOKEN",
    "slack_channel": "SLACK_CHANNEL",
    "project_name": "PROJECT_NAME",
    "project_logo": "PROJECT_LOGO",
    "release_version": "RELEASE_VERSION",
    "release_url": "RELEASE_URL",
    "release_notes": "RELEASE_NOTES",
}

CLI_FLAGS = {
    "SLACK_BOT_TOKEN": "--slack-bot-token",
    "SLACK_CHANNEL": "--slack-channel",
    "PROJECT_NAME": "--project-name",
    "PROJECT_LOGO": "--project-logo",
    "RELEASE_VERSION": "--release-version",
    "RELEASE_URL": "--release-url",
    "RELEASE_NOTES": "--release-notes",
}


def _read_action_yml() -> str:
    return ACTION_YML.read_text(encoding="utf-8")


def _step_blocks(action_text: str) -> list[str]:
    """Split composite action steps on the `    - name:` boundary."""
    parts = re.split(r"(?m)^    - name:", action_text)
    return list(parts[1:])


def _run_script(step_block: str) -> str | None:
    match = re.search(
        r"(?m)^      run: \|\n((?:        .*\n?)*)",
        step_block,
    )
    if match:
        lines = []
        for line in match.group(1).splitlines():
            lines.append(line[8:] if line.startswith("        ") else line)
        return "\n".join(lines) + "\n"

    match = re.search(r"(?m)^      run: (.+)$", step_block)
    if match:
        return match.group(1).strip() + "\n"
    return None


def _env_mapping(step_block: str) -> dict[str, str]:
    match = re.search(
        r"(?m)^      env:\n((?:        .*\n?)*)",
        step_block,
    )
    if not match:
        return {}
    mapping = {}
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if not stripped or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        mapping[key.strip()] = value.strip()
    return mapping


def _notifier_step(action_text: str) -> str:
    for block in _step_blocks(action_text):
        if block.lstrip().startswith("Run Notifier Script"):
            return block
    raise AssertionError("Run Notifier Script step not found in action.yml")


class ActionYmlInputSafetyTests(unittest.TestCase):
    """Static and shell-level checks for GitHub Actions input handling."""

    def test_run_scripts_do_not_interpolate_untrusted_inputs(self):
        """Fail if any run: script still interpolates action inputs."""
        action_text = _read_action_yml()
        for block in _step_blocks(action_text):
            script = _run_script(block)
            if script is None:
                continue
            for input_name in UNTRUSTED_INPUTS:
                needle = "${{ inputs." + input_name + " }}"
                self.assertNotIn(
                    needle,
                    script,
                    msg=(
                        f"Untrusted input '{input_name}' is interpolated into "
                        "a run: script"
                    ),
                )
            self.assertNotIn("${{ inputs.", script)

    def test_notifier_step_passes_every_input_through_env(self):
        """Require env: mappings and quoted shell variables for every input."""
        step = _notifier_step(_read_action_yml())
        env_map = _env_mapping(step)
        script = _run_script(step)
        self.assertIsNotNone(script)

        for input_name, env_name in INPUT_ENV_MAP.items():
            self.assertEqual(
                env_map.get(env_name),
                "${{ inputs." + input_name + " }}",
            )
            flag = CLI_FLAGS[env_name]
            self.assertIn(f'{flag} "${env_name}"', script)

    def test_release_notes_metacharacters_are_not_executed_by_shell(self):
        """Keep backticks, $(), quotes, and newlines as literal release notes."""
        self._assert_inputs_passed_literally(
            {
                "RELEASE_NOTES": self._dangerous_release_notes(),
            }
        )

    def test_all_inputs_with_shell_metacharacters_are_passed_literally(self):
        """Ensure every action input survives shell metacharacters unchanged."""
        marker_dir = Path(tempfile.mkdtemp(prefix="slack-notifier-inject-"))
        payloads = {}
        for env_name in INPUT_ENV_MAP.values():
            marker = marker_dir / env_name.lower()
            payloads[env_name] = (
                f"`touch {marker}.backtick` "
                f"$(touch {marker}.dollar) "
                f"${{IFS}}touch${{IFS}}{marker}.ifs; "
                f'touch {marker}.semi | touch {marker}.pipe && '
                f"touch {marker}.and\n"
                f"quotes: \"double\" and 'single' \\ bang!"
            )

        captured = self._run_notifier_script(payloads)
        for env_name, payload in payloads.items():
            flag = CLI_FLAGS[env_name]
            self.assertEqual(captured[flag], payload)
            marker = marker_dir / env_name.lower()
            for suffix in (
                ".backtick",
                ".dollar",
                ".ifs",
                ".semi",
                ".pipe",
                ".and",
            ):
                self.assertFalse(
                    Path(str(marker) + suffix).exists(),
                    msg=f"Shell executed payload for {env_name}{suffix}",
                )

    def _dangerous_release_notes(self) -> str:
        return (
            "OpenShadingLanguage notes with `fmod(a,b)` and "
            "`touch /tmp/slack-notifier-should-not-exist`\n"
            "$(touch /tmp/slack-notifier-should-not-exist-dollar)\n"
            "Quotes: \"double\" and 'single'\n"
            "Metacharacters: ; | & $HOME ${IFS} * ? [abc] \\ !\n"
            "More markdown: `code span` and $(uname -a)\n"
        )

    def _assert_inputs_passed_literally(self, overrides: dict[str, str]) -> None:
        defaults = {
            "SLACK_BOT_TOKEN": "xoxb-test-token",
            "SLACK_CHANNEL": "#releases",
            "PROJECT_NAME": "My Project",
            "PROJECT_LOGO": "https://example.com/logo.png",
            "RELEASE_VERSION": "v1.16.2.0",
            "RELEASE_URL": "https://github.com/example/repo/releases/tag/v1.16.2.0",
            "RELEASE_NOTES": "plain notes",
        }
        defaults.update(overrides)
        captured = self._run_notifier_script(defaults)
        for env_name, value in defaults.items():
            self.assertEqual(captured[CLI_FLAGS[env_name]], value)

        marker_paths = [
            Path("/tmp/slack-notifier-should-not-exist"),
            Path("/tmp/slack-notifier-should-not-exist-dollar"),
        ]
        for path in marker_paths:
            self.assertFalse(path.exists(), msg=f"Shell executed and created {path}")

    def _run_notifier_script(self, env_values: dict[str, str]) -> dict[str, str]:
        step = _notifier_step(_read_action_yml())
        script = _run_script(step)
        self.assertIsNotNone(script)

        with tempfile.TemporaryDirectory(prefix="slack-notifier-action-") as tmp:
            tmp_path = Path(tmp)
            argv_path = tmp_path / "argv.json"
            stub_poetry = tmp_path / "poetry"
            stub_poetry.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'if [[ "${1:-}" != "run" ]]; then\n'
                '  echo "unexpected poetry invocation: $*" >&2\n'
                "  exit 99\n"
                "fi\n"
                "shift\n"
                'python3 - "$ARGV_JSON" "$@" <<\'PY\'\n'
                "import json, sys\n"
                "from pathlib import Path\n"
                "Path(sys.argv[1]).write_text(json.dumps(sys.argv[2:]), encoding='utf-8')\n"
                "PY\n",
                encoding="utf-8",
            )
            stub_poetry.chmod(stub_poetry.stat().st_mode | stat.S_IEXEC)

            script_path = tmp_path / "run-notifier.sh"
            script_path.write_text(script, encoding="utf-8")

            env = os.environ.copy()
            env.update(env_values)
            env["ARGV_JSON"] = str(argv_path)
            env["PATH"] = str(tmp_path) + os.pathsep + env.get("PATH", "")

            completed = subprocess.run(
                [
                    "bash",
                    "--noprofile",
                    "--norc",
                    "-eo",
                    "pipefail",
                    str(script_path),
                ],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                completed.returncode,
                0,
                msg=(
                    "Notifier run script failed.\n"
                    f"stdout:\n{completed.stdout}\n"
                    f"stderr:\n{completed.stderr}"
                ),
            )
            argv = json.loads(argv_path.read_text(encoding="utf-8"))

        self.assertGreaterEqual(len(argv), 2)
        self.assertEqual(argv[0], "python")
        self.assertEqual(argv[1], "main.py")

        captured = {}
        args = argv[2:]
        self.assertEqual(len(args) % 2, 0)
        for index in range(0, len(args), 2):
            captured[args[index]] = args[index + 1]
        return captured


class MainReleaseNotesMetacharacterTests(unittest.TestCase):
    """CLI handling of release notes that contain shell metacharacters."""

    @patch(
        "sys.argv",
        [
            "main.py",
            "--project-name",
            "MyProject",
            "--slack-bot-token",
            "xoxb-test-token",
            "--project-logo",
            "https://example.com/logo.png",
            "--release-version",
            "v1.16.2.0",
            "--release-url",
            "https://github.com/example/repo/releases/tag/v1.16.2.0",
            "--release-notes",
            "Use `fmod(a,b)` and $(uname) with \"quotes\" and 'apostrophes'\n"
            "second line; echo injected | cat",
            "--slack-channel",
            "#releases",
        ],
    )
    @patch("main.WebClient")
    def test_main_preserves_release_notes_with_metacharacters(
        self, mock_web_client_class
    ):
        """Post release notes containing shell metacharacters unchanged."""
        mock_client = MagicMock()
        mock_web_client_class.return_value = mock_client
        mock_client.chat_postMessage.return_value = {"ok": True, "ts": "1.0"}

        main()

        mock_client.chat_postMessage.assert_called_once()
        posted_notes = json.loads(
            mock_client.chat_postMessage.call_args.kwargs["attachments"]
        )[0]["blocks"][0]["text"]["text"]
        self.assertIn("`fmod(a,b)`", posted_notes)
        self.assertIn("$(uname)", posted_notes)
        self.assertIn("second line; echo injected | cat", posted_notes)


if __name__ == "__main__":
    unittest.main()
