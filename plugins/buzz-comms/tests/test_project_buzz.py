#!/usr/bin/env python3
"""Isolated tests for the portable project-buzz helper.

No relay and no real Buzz CLI are involved: a fake ``buzz`` binary records the
arguments it was called with, so the tests assert the protocol contract
(marker format, validation, deduplication, project routing) rather than
network behaviour.

Run with:  python3 -m unittest discover -s plugins/buzz-comms/tests
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

# The helper has no .py suffix, so an explicit source loader is required.
import importlib.util
from importlib.machinery import SourceFileLoader

_loader = SourceFileLoader("project_buzz", str(SCRIPTS / "project-buzz"))
_spec = importlib.util.spec_from_loader("project_buzz", _loader)
project_buzz = importlib.util.module_from_spec(_spec)
_loader.exec_module(project_buzz)


FAKE_BUZZ = """#!/usr/bin/env python3
import json, os, sys
argv = sys.argv[1:]
# The helper sends message text on stdin as "--content -" so a long post does
# not hit the Windows command-line limit. Log the resolved text in its place,
# so assertions keep reading the content they always read.
if "--content" in argv:
    index = argv.index("--content") + 1
    if index < len(argv) and argv[index] == "-":
        argv[index] = sys.stdin.buffer.read().decode("utf-8")
    elif os.environ.get("FAKE_BUZZ_REQUIRE_STDIN") == "1":
        sys.stderr.write("content was passed as an argument, not on stdin\\n")
        sys.exit(3)
log = os.environ["FAKE_BUZZ_LOG"]
with open(log, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(argv) + "\\n")
env_log = os.environ.get("FAKE_BUZZ_ENV_LOG")
if env_log:
    with open(env_log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({name: os.environ.get(name) for name in (
            "BUZZ_RELAY_URL", "BUZZ_PRIVATE_KEY", "BUZZ_AUTH_TAG")}) + "\\n")
sleep_sec = os.environ.get("FAKE_BUZZ_SLEEP")
if sleep_sec:
    import time
    time.sleep(float(sleep_sec))
if os.environ.get("FAKE_BUZZ_FAIL") == "1":
    sys.stderr.write("relay unavailable\\n")
    sys.exit(2)
if os.environ.get("FAKE_BUZZ_MEMBERSHIP_DENIED") == "1":
    sys.stderr.write("relay error 403: relay_membership_required\\n")
    sys.exit(2)
if sys.argv[1:3] == ["channels", "list"]:
    print(json.dumps([
        {"channel_id": "11111111-1111-1111-1111-111111111111", "name": "codeapp-agent"},
        {"channel_id": "22222222-2222-2222-2222-222222222222", "name": "maas-ng-agent"},
    ]))
elif sys.argv[1:3] == ["channels", "members"]:
    print(json.dumps(["c" * 64, "d" * 64]))
elif sys.argv[1:5] == ["--format", "compact", "users", "get"]:
    if os.environ.get("FAKE_BUZZ_BAD_PROFILES") == "1":
        print("not-json")
    else:
        profiles = [
            {"pubkey": "c" * 64, "display_name": "FirstMate"},
            {"pubkey": "d" * 64, "display_name": "CodeApp Repo-Agent"},
        ]
        # Any other requested key has a profile unless the test withholds it.
        if os.environ.get("FAKE_BUZZ_NO_PROFILE") != "1":
            known = {profile["pubkey"] for profile in profiles}
            args = sys.argv[1:]
            for index, arg in enumerate(args[:-1]):
                if arg == "--pubkey" and args[index + 1] not in known:
                    profiles.append({"pubkey": args[index + 1], "display_name": "Agent"})
        print(json.dumps(profiles))
elif sys.argv[1:3] == ["messages", "thread"]:
    raw = os.environ.get("FAKE_BUZZ_MESSAGES", "[]")
    args = sys.argv[1:]
    target = args[args.index("--event") + 1] if "--event" in args else ""
    events = json.loads(raw)
    matched = []
    for event in events:
        if event.get("id") == target:
            matched.append(event)
            continue
        tags = event.get("tags") or []
        if any(isinstance(t, list) and len(t) >= 2 and t[0] == "e" and t[1] == target for t in tags):
            matched.append(event)
    matched.sort(key=lambda event: event.get("created_at", 0))
    sys.stdout.buffer.write(json.dumps(matched, ensure_ascii=False).encode("utf-8"))
elif sys.argv[1:3] == ["messages", "get"]:
    # The real CLI is a binary that writes UTF-8 bytes whatever its locale;
    # FAKE_BUZZ_MESSAGES may hold characters the invoking console cannot
    # encode, so print() would die before the helper under test even runs.
    # Like the relay, it applies --since and the inclusive --before (Nostr
    # until), keeps the newest --limit events and prints them oldest first.
    raw = os.environ.get("FAKE_BUZZ_MESSAGES", "[]")
    args = sys.argv[1:]
    def option(name):
        return int(args[args.index(name) + 1]) if name in args else None
    events = json.loads(raw)
    since, before, limit = option("--since"), option("--before"), option("--limit")
    events = [
        event for event in events
        if (since is None or event.get("created_at", 0) >= since)
        and (before is None or event.get("created_at", 0) <= before)
    ]
    events.sort(key=lambda event: event.get("created_at", 0))
    if limit is not None:
        events = events[-limit:]
    sys.stdout.buffer.write(json.dumps(events, ensure_ascii=False).encode("utf-8"))
else:
    print(json.dumps({"accepted": True, "event_id": "a" * 64}))
"""


def write_fake_buzz(directory: Path, stem: str = "buzz") -> Path:
    """Create the fake CLI and return the path that is actually executable.

    Windows honours neither the shebang nor an extensionless file: CreateProcess
    answers WinError 193. So the payload goes into a .py file and a .cmd shim in
    front of it carries the interpreter. `sys.executable` rather than a bare
    `python`, because the test machine may only have the `py` launcher on PATH.
    """
    impl = directory / "{0}_impl.py".format(stem)
    impl.write_text(FAKE_BUZZ, encoding="utf-8")

    if os.name == "nt":
        shim = directory / "{0}.cmd".format(stem)
        shim.write_text(
            '@echo off\r\n"{0}" "{1}" %*\r\n'.format(sys.executable, impl),
            encoding="utf-8",
        )
        return shim

    target = directory / stem
    target.write_text(FAKE_BUZZ, encoding="utf-8")
    target.chmod(0o755)
    return target


class HelperTestCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="buzz-agent-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        # Registered after the rmtree cleanup, so it runs before it (LIFO):
        # Windows refuses to delete a directory that is still the cwd.
        self.addCleanup(os.chdir, os.getcwd())

        self.home = self.root / "config"
        self.home.mkdir()
        self.log = self.root / "calls.jsonl"

        self.fake_buzz = write_fake_buzz(self.root)

        self.workspace = self.root / "work" / "codeapp"
        self.workspace.mkdir(parents=True)

        os.environ["BUZZ_AGENT_HOME"] = str(self.home)
        os.environ["FAKE_BUZZ_LOG"] = str(self.log)
        os.environ.pop("FAKE_BUZZ_FAIL", None)
        os.environ.pop("FAKE_BUZZ_BAD_PROFILES", None)
        os.environ.pop("FAKE_BUZZ_MEMBERSHIP_DENIED", None)
        os.environ.pop("FAKE_BUZZ_SLEEP", None)
        os.environ.pop("FAKE_BUZZ_MESSAGES", None)
        os.environ.pop("FAKE_BUZZ_REQUIRE_STDIN", None)
        os.environ.pop("FAKE_BUZZ_NO_PROFILE", None)
        self.addCleanup(os.environ.pop, "FAKE_BUZZ_NO_PROFILE", None)
        self.addCleanup(os.environ.pop, "BUZZ_AGENT_HOME", None)
        self.addCleanup(os.environ.pop, "FAKE_BUZZ_LOG", None)
        self.addCleanup(os.environ.pop, "FAKE_BUZZ_BAD_PROFILES", None)
        self.addCleanup(os.environ.pop, "FAKE_BUZZ_MEMBERSHIP_DENIED", None)
        self.addCleanup(os.environ.pop, "FAKE_BUZZ_SLEEP", None)
        self.addCleanup(os.environ.pop, "FAKE_BUZZ_MESSAGES", None)
        self.addCleanup(os.environ.pop, "BUZZ_AGENT_CLI_TIMEOUT_SECONDS", None)

        self.write_config()
        self.write_identity()

    def write_config(self, agent_name="claude.stratos", projects=None):
        if projects is None:
            projects = {
                str(self.workspace): {
                    "repo_id": "codeapp",
                    "channel_id": "11111111-1111-1111-1111-111111111111",
                }
            }
        (self.home / "config.json").write_text(
            json.dumps(
                {
                    "relay_url": "https://relay.example",
                    "buzz_bin": str(self.fake_buzz),
                    "agent_name": agent_name,
                    "projects": projects,
                }
            ),
            encoding="utf-8",
        )

    def write_identity(self):
        path = self.home / "identity.json"
        path.write_text(
            json.dumps(
                {
                    "private_key": "deadbeef",
                    "public_key": "b" * 64,
                    "auth_tag": '{"tag":"value"}',
                }
            ),
            encoding="utf-8",
        )
        path.chmod(0o600)

    def calls(self):
        if not self.log.is_file():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines() if line]

    def sent_content(self, index=0):
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        return sends[index][sends[index].index("--content") + 1]

    def run_cli(self, argv):
        return project_buzz.main(argv)


class MarkerFormat(HelperTestCase):
    def test_start_marker_matches_the_pilot_protocol(self):
        os.chdir(self.workspace)
        self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne Arbeit"]))
        self.assertTrue(
            self.sent_content().startswith(
                "[AGENT-ACTIVITY:started:claude.stratos:u-1]: #\n\n"
            )
        )

    def test_result_marker_matches_the_pilot_protocol(self):
        os.chdir(self.workspace)
        root = "a" * 64
        self.assertEqual(0, self.run_cli(["result", "u-2", root, "Fertig"]))
        self.assertEqual(
            "[AGENT-RESULT:claude.stratos:u-2]: #\n\nFertig\n\n[AGENT-VER:{0}]: #".format(
                project_buzz.HELPER_VERSION
            ),
            self.sent_content(),
        )

    def test_marker_line_is_a_definition_readers_do_not_see(self):
        # CommonMark drops a link reference definition from the rendered
        # output. The definition must sit alone on the first line and a blank
        # line must end it, or a quoted first line would become its title.
        os.chdir(self.workspace)
        root = "a" * 64
        text = '"Zitat" am Anfang\n\n- Punkt'
        self.assertEqual(0, self.run_cli(["result", "u-7", root, text]))
        first, blank, rest = self.sent_content().split("\n", 2)
        self.assertRegex(first, r"^\[AGENT-RESULT:claude\.stratos:u-7\]: #$")
        self.assertEqual("", blank)
        self.assertEqual(
            "{0}\n\n[AGENT-VER:{1}]: #".format(text, project_buzz.HELPER_VERSION),
            rest,
        )

    def test_parsers_still_find_the_marker_at_the_start(self):
        os.chdir(self.workspace)
        self.assertEqual(0, self.run_cli(["start", "u-8", "Beginne Arbeit"]))
        content = self.sent_content()
        match = project_buzz.parse_marker(content)
        self.assertEqual(0, match.start())
        self.assertEqual(
            ("started", "claude.stratos", "u-8"), match.groups()
        )
        self.assertEqual(
            "Beginne Arbeit", project_buzz.text_after_marker(content, match)
        )

    def test_progress_and_blocked_use_the_phase_in_the_marker(self):
        os.chdir(self.workspace)
        root = "a" * 64
        self.run_cli(["progress", "u-3", root, "Zwischenstand"])
        self.run_cli(["blocked", "u-4", root, "Warte auf Freigabe"])
        self.assertTrue(
            self.sent_content(0).startswith("[AGENT-ACTIVITY:progress:claude.stratos:u-3]")
        )
        self.assertTrue(
            self.sent_content(1).startswith("[AGENT-ACTIVITY:blocked:claude.stratos:u-4]")
        )

    def test_im_kanal_broadcasts_a_closing_reply(self):
        os.chdir(self.workspace)
        root = "a" * 64
        self.run_cli(["result", "u-9", root, "Fertig", "--im-kanal"])
        self.run_cli(["blocked", "u-10", root, "Warte", "--im-kanal"])
        self.run_cli(["result", "u-11", root, "Fertig"])
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertIn("--broadcast", sends[0])
        self.assertIn("--broadcast", sends[1])
        self.assertNotIn("--broadcast", sends[2])

    def test_im_kanal_is_not_offered_for_start_or_progress(self):
        os.chdir(self.workspace)
        with self.assertRaises(SystemExit):
            self.run_cli(["start", "u-12", "Los", "--im-kanal"])
        with self.assertRaises(SystemExit):
            self.run_cli(["progress", "u-13", "a" * 64, "Weiter", "--im-kanal"])
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "send"]])

    def test_reply_to_is_passed_for_threaded_phases_only(self):
        os.chdir(self.workspace)
        root = "a" * 64
        self.run_cli(["start", "u-5", "Los"])
        self.run_cli(["result", "u-6", root, "Fertig"])
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertNotIn("--reply-to", sends[0])
        self.assertIn("--reply-to", sends[1])
        self.assertEqual(root, sends[1][sends[1].index("--reply-to") + 1])


class AgentNameEnforcement(HelperTestCase):
    def test_bare_client_name_is_rejected(self):
        # A bare "claude" would be attributed to the owner's seat ledger.
        self.write_config(agent_name="claude")
        os.chdir(self.workspace)
        self.assertEqual(1, self.run_cli(["start", "u-1", "Beginne"]))
        self.assertEqual([], self.calls())

    def test_uppercase_name_is_rejected(self):
        self.write_config(agent_name="Claude.Stratos")
        os.chdir(self.workspace)
        self.assertEqual(1, self.run_cli(["start", "u-1", "Beginne"]))

    def test_dotted_name_is_accepted(self):
        self.write_config(agent_name="codex.petra")
        os.chdir(self.workspace)
        self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        self.assertIn("codex.petra", self.sent_content())


class ContentValidation(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)

    def test_empty_content_is_rejected(self):
        self.assertEqual(1, self.run_cli(["start", "u-1", ""]))
        self.assertEqual([], self.calls())

    def test_refusals_keep_the_wording_the_owner_watchdog_reads(self):
        # factory_health treats these substrings as a permanent refusal and
        # rewrites the post; any other wording makes it retry the same text.
        cases = [
            ("x" * 16001, "must contain 1-16000 characters"),
            ("Plan fuer morgen.", "German Buzz prose must use real umlauts"),
            ("Schlüssel nsec1" + "q" * 58, "must not contain secret material"),
            ("[FABRIK-AUFTRAG:scout:x] Auftrag", "must not mention an agent"),
            ("@FirstMate bitte prüfen", "must not mention an agent"),
        ]
        for index, (content, wording) in enumerate(cases):
            with self.subTest(wording=wording):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    self.assertEqual(1, self.run_cli(["start", "u-%d" % index, content]))
                self.assertIn(wording, stderr.getvalue())
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "send"]])


    def test_overlong_content_is_rejected(self):
        self.assertEqual(1, self.run_cli(["start", "u-1", "x" * 16001]))
        self.assertEqual([], self.calls())

    def test_maximum_length_content_is_accepted(self):
        self.assertEqual(0, self.run_cli(["start", "u-1", "x" * 16000]))

    def test_umlauts_survive_the_pipe_to_the_cli(self):
        """The pipe must be UTF-8, not whatever the locale prefers.

        Text mode encodes with `locale.getpreferredencoding()`, which on
        Windows is the ANSI code page: `ü` leaves as the single byte 0xFC and
        the CLI, which reads stdin as strict UTF-8, rejects it. Since every
        German lifecycle message carries umlauts, the locale default would
        break exactly the messages the skill requires.
        """
        content = "Grüße vom Prüfstand: die Straße heißt jetzt anders, größer und schöner."

        self.assertEqual(0, self.run_cli(["start", "u-1", content]))
        sends = [call for call in self.calls() if call[:2] == ["messages", "send"]]
        self.assertEqual(1, len(sends))
        published = sends[0][sends[0].index("--content") + 1]
        self.assertIn(content, published)
        self.assertIn("ü", published)
        self.assertIn("ß", published)

    def test_message_text_never_travels_as_a_command_line_argument(self):
        """Windows caps a command line near 8000 characters.

        A 16000 character post passed as an argv value dies there with "The
        command line is too long" before it reaches the relay, which is how CI
        caught it. The text has to go in on stdin as `--content -`.
        """
        os.environ["FAKE_BUZZ_REQUIRE_STDIN"] = "1"
        self.addCleanup(os.environ.pop, "FAKE_BUZZ_REQUIRE_STDIN", None)

        self.assertEqual(0, self.run_cli(["start", "u-1", "x" * 16000]))
        sends = [call for call in self.calls() if call[:2] == ["messages", "send"]]
        self.assertEqual(1, len(sends))
        self.assertIn("x" * 16000, sends[0][sends[0].index("--content") + 1])

    def test_mention_is_rejected(self):
        self.assertEqual(1, self.run_cli(["start", "u-1", "ping @firstmate"]))
        self.assertEqual(
            [], [call for call in self.calls() if call[:2] == ["messages", "send"]]
        )

    def test_technical_at_signs_are_accepted(self):
        content = "Prüft @media, @types/react, @param und support@example.com."
        self.assertEqual(0, self.run_cli(["start", "u-tech", content]))
        self.assertIn(content, self.sent_content())

    def test_german_ascii_substitutions_are_rejected(self):
        samples = (
            "Plan fuer den nächsten Schritt.",
            "Es folgen fuenf Punkte.",
            "Naechster Schritt ist die Umsetzung.",
            "Buendel A beginnt morgen.",
            "Der Plan wurde geaendert.",
            "Der Commit ist geprueft.",
            "Die Dokumentation ist veroeffentlicht.",
            "Der Test wurde ausgefuehrt.",
            "Der Dienst laeuft.",
            "Die Loesung ist dokumentiert.",
            "Das wuerde den Fehler beheben.",
            "pruefen/freigeben ist kein Pfad.",
        )
        for index, content in enumerate(samples):
            with self.subTest(content=content):
                self.assertEqual(
                    1,
                    self.run_cli(["start", "u-umlaut-{0}".format(index), content]),
                )
        self.assertEqual(
            [],
            [call for call in self.calls() if call[:2] == ["messages", "send"]],
        )

    def test_real_german_umlauts_are_accepted(self):
        content = "Plan für die nächste Welle mit fünf Punkten. Danach Bündel A."
        self.assertEqual(0, self.run_cli(["start", "u-real-umlauts", content]))
        self.assertIn(content, self.sent_content())

    def test_code_paths_urls_and_quotes_are_exempt_from_german_lint(self):
        content = (
            "Geändert: `docs/fuer-agenten.md`.\n"
            "Doppelt: ``fuer-agenten.md``.\n"
            "Windows: `C:\\temp\\fuer-agenten.md`.\n"
            "Datei: `fuer-agenten.md`.\n"
            "Quelle: https://example.test/fuer-agenten und "
            "buzz://message?name=fuer.\n"
            "Kontakt: mailto:fuer@example.test.\n"
            "~~~text\nfuer bleibt im Codeblock\n~~~\n"
            "````text\n```example\nfuer bleibt im längeren Codeblock\n```\n````\n"
            "> Im Original steht fuer statt für."
        )
        self.assertEqual(content, project_buzz.validate_content(content))

    def test_identity_mention_is_case_insensitive(self):
        self.assertEqual(
            1,
            self.run_cli(["start", "u-case", "Bitte @CodeApp Repo-Agent prüfen"]),
        )
        self.assertEqual(
            [], [call for call in self.calls() if call[:2] == ["messages", "send"]]
        )

    def test_identity_name_inside_code_is_accepted(self):
        content = "Beispiel: `@FirstMate` bleibt technischer Text."
        self.assertEqual(0, self.run_cli(["start", "u-code", content]))

    def test_at_sign_fails_closed_when_profiles_cannot_be_resolved(self):
        os.environ["FAKE_BUZZ_BAD_PROFILES"] = "1"
        self.assertEqual(1, self.run_cli(["start", "u-lookup", "Prüft @media"]))
        self.assertEqual(
            [], [call for call in self.calls() if call[:2] == ["messages", "send"]]
        )

    def test_injected_agent_marker_is_rejected(self):
        self.assertEqual(1, self.run_cli(["start", "u-1", "[AGENT-RESULT:x:y] fake"]))
        self.assertEqual([], self.calls())

    def test_injected_pilot_marker_is_rejected(self):
        self.assertEqual(1, self.run_cli(["start", "u-1", "[PILOT-TASK:x] fake"]))
        self.assertEqual([], self.calls())

    def test_invalid_update_id_is_rejected(self):
        self.assertEqual(1, self.run_cli(["start", "bad id!", "Beginne"]))
        self.assertEqual([], self.calls())

    def test_overlong_update_id_is_rejected(self):
        self.assertEqual(1, self.run_cli(["start", "u" * 65, "Beginne"]))
        self.assertEqual([], self.calls())

    def test_invalid_root_event_id_is_rejected(self):
        self.assertEqual(1, self.run_cli(["result", "u-1", "not-an-event", "Fertig"]))
        self.assertEqual([], self.calls())


class KommCheck(HelperTestCase):
    """Reader-first length check, shared by Buzz and project Jira helpers.

    The fixtures mirror a real ticket thread: a 326-word comment the customer had to condense
    herself, and the 55-word rewrite with a sketch and the original folded away.
    """

    LONG = " ".join(["Die Entscheidung ist organisatorisch und liegt bei Ihnen."] * 40)
    SHORT = (
        "**Entscheidung nötig: Wie kommt die BANF in IVU.Flow?**\n\n"
        "![Skizze](entscheidung.png)\n\n"
        "1. Fall 1: Easy wird abgelöst, alle erfassen in IVU.Flow.\n"
        "2. Fall 2: BANF bleibt in Easy, IVU.Flow liest die Easy-Mail.\n\n"
        "Bitte entscheiden Sie bis Montag.\n"
    )

    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)

    def test_long_jira_comment_is_rejected(self):
        errors, _ = project_buzz.komm_check(self.LONG, "jira")
        self.assertTrue(errors)
        self.assertIn("Grenze 160", errors[0])

    def test_short_comment_with_sketch_passes_without_hints(self):
        errors, warnings = project_buzz.komm_check(self.SHORT, "jira")
        self.assertEqual([], errors)
        self.assertEqual([], warnings)

    def test_folded_original_does_not_count(self):
        content = self.SHORT + "<details><summary>Original</summary>\n" + self.LONG + "\n</details>"
        errors, _ = project_buzz.komm_check(content, "jira")
        self.assertEqual([], errors)

    def test_buzz_counts_folded_text_because_buzz_cannot_fold(self):
        content = self.SHORT + "<details><summary>Original</summary>\n" + self.LONG + "\n</details>"
        errors, warnings = project_buzz.komm_check(content, "buzz")
        self.assertTrue(errors)
        self.assertNotIn("<details>", errors[0])
        self.assertTrue(any("zeigt <details> als Text" in w for w in warnings))

    def test_long_buzz_update_requires_visible_structure_before_send(self):
        prose = " ".join(["Der Stand ist geprüft."] * 45)
        for prefix in ("", "## Belege\n\n", "```text\n- Scheinstruktur\n```\n\n", "~~~text\n- Eins\n- Zwei\n~~~\n\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(1, self.run_cli(["result", "u-structure", "a" * 64, prefix + prose]))
                self.assertEqual([], self.calls())

    def test_lists_tables_and_images_allow_long_update(self):
        prose = " ".join(["Der Stand ist geprüft."] * 45)
        for structure in ("- Erster Befund\n- Zweiter Befund", "| Fall | Stand |\n|---|---|\n| Eins | geprüft |", "![Geprüfter Ablauf](https://example.com/flow.png)"):
            with self.subTest(structure=structure):
                self.assertEqual(0, self.run_cli(["result", "u-good-" + str(len(structure)), "a" * 64, prose + "\n\n" + structure]))

    def test_heading_single_bullet_and_fake_table_do_not_count(self):
        for structure in ("## Belege", "- Ein Befund", "| Wort | Wort |", "`- Eins`\n`- Zwei`", "    - Eins\n    - Zwei", "~~~\n![Bild](example.png)\n~~~"):
            with self.subTest(structure=structure):
                self.assertFalse(project_buzz.komm_has_structure(structure))

    def test_jira_structure_remains_advisory(self):
        prose = " ".join(["Der Stand ist geprüft."] * 30)
        errors, _ = project_buzz.komm_check(prose, "jira")
        self.assertEqual([], errors)

    def test_named_reason_turns_rejection_into_hint(self):
        errors, warnings = project_buzz.komm_check(self.LONG, "jira", "Protokoll")
        self.assertEqual([], errors)
        self.assertTrue(any("Grund: Protokoll" in w for w in warnings))

    def test_loose_questions_and_prose_block_are_flagged(self):
        text = "Wer entscheidet? Bis wann? " + " ".join(["wort"] * 70)
        _, warnings = project_buzz.komm_check(text, "buzz")
        self.assertTrue(any("Fragen im Fließtext" in w for w in warnings))
        self.assertTrue(any("Absatz mit" in w for w in warnings))

    def test_buzz_lifecycle_update_over_limit_is_not_sent(self):
        content = " ".join(["Stand geprüft und dokumentiert."] * 80)
        self.assertEqual(1, self.run_cli(["start", "u-long", content]))
        self.assertEqual([], self.calls())

    def test_buzz_lifecycle_update_with_komm_lang_is_sent(self):
        content = " ".join(["Stand geprüft und dokumentiert."] * 80)
        os.environ["KOMM_LANG"] = "Abschlussbericht mit Tabelle"
        try:
            self.assertEqual(0, self.run_cli(["start", "u-long-ok", content]))
        finally:
            del os.environ["KOMM_LANG"]

    def test_cli_reads_file_and_exits_nonzero_on_rejection(self):
        path = Path(self.workspace) / "kommentar.md"
        path.write_text(self.LONG, encoding="utf-8")
        self.assertEqual(1, self.run_cli(["komm-check", "--profil", "jira", str(path)]))
        path.write_text(self.SHORT, encoding="utf-8")
        self.assertEqual(0, self.run_cli(["komm-check", "--profil", "jira", str(path)]))


class Skizze(HelperTestCase):
    def test_decision_sketch_is_wellformed_svg_with_all_steps(self):
        import xml.etree.ElementTree as ET
        svg = project_buzz.skizze_svg({"typ": "entscheidung", "titel": "Wie?", "faelle": [
            {"name": "Fall 1", "schritte": ["A & B", "C"], "stand": "fertig"},
            {"name": "Fall 2", "schritte": ["D"], "braucht": "Daten <IT>"}]})
        ET.fromstring(svg)
        for text in ("A &amp; B", "Fall 2", "Daten &lt;IT&gt;", "Braucht:"):
            self.assertIn(text, svg)

    def test_timeline_needs_two_points(self):
        with self.assertRaises(project_buzz.UserError):
            project_buzz.skizze_svg({"typ": "zeitstrahl", "punkte": [{"marke": "Tag 0"}]})

    def test_unknown_type_fails_loudly(self):
        with self.assertRaises(project_buzz.UserError):
            project_buzz.skizze_svg({"typ": "torte"})


class AttachmentPublishing(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)

    def test_files_are_published_top_level_without_lifecycle_marker(self):
        desktop = self.root / "desktop.png"
        mobile = self.root / "mobile.png"
        desktop.write_bytes(b"desktop")
        mobile.write_bytes(b"mobile")

        self.assertEqual(
            0,
            self.run_cli(
                [
                    "attach",
                    "screens-1",
                    "Desktop und Mobil, extern geprüft",
                    str(desktop),
                    str(mobile),
                ]
            ),
        )

        send = [c for c in self.calls() if c[:2] == ["messages", "send"]][0]
        self.assertNotIn("--reply-to", send)
        self.assertEqual("Desktop und Mobil, extern geprüft", self.sent_content())
        self.assertEqual(2, send.count("--file"))
        self.assertIn(str(desktop.resolve()), send)
        self.assertIn(str(mobile.resolve()), send)

    def test_missing_attachment_is_rejected_before_publish(self):
        self.assertEqual(
            1,
            self.run_cli(
                ["attach", "screens-2", "Screenshot", str(self.root / "missing.png")]
            ),
        )
        self.assertEqual([], self.calls())

    def test_attachment_retry_is_deduplicated(self):
        screenshot = self.root / "screen.png"
        screenshot.write_bytes(b"screen")
        arguments = ["attach", "screens-3", "Screenshot", str(screenshot)]

        self.assertEqual(0, self.run_cli(arguments))
        self.assertEqual(0, self.run_cli(arguments))
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertEqual(1, len(sends))


class Deduplication(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)

    def test_same_phase_and_id_publishes_once(self):
        self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertEqual(1, len(sends))

    def test_failed_publish_releases_the_lock_for_retry(self):
        os.environ["FAKE_BUZZ_FAIL"] = "1"
        self.assertEqual(1, self.run_cli(["start", "u-1", "Beginne"]))
        os.environ.pop("FAKE_BUZZ_FAIL")
        self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertEqual(2, len(sends))

    def test_different_phases_share_no_lock(self):
        root = "a" * 64
        self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        self.assertEqual(0, self.run_cli(["result", "u-1", root, "Fertig"]))
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertEqual(2, len(sends))


class ProjectRouting(HelperTestCase):
    def test_subdirectory_resolves_to_the_registered_project(self):
        nested = self.workspace / "bridge" / "tests"
        nested.mkdir(parents=True)
        os.chdir(nested)
        self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        send = [c for c in self.calls() if c[:2] == ["messages", "send"]][0]
        self.assertEqual(
            "11111111-1111-1111-1111-111111111111", send[send.index("--channel") + 1]
        )

    def test_longest_matching_workspace_wins(self):
        inner = self.workspace / "vendor" / "maas-ng"
        inner.mkdir(parents=True)
        projects = {
            str(self.workspace): {
                "repo_id": "codeapp",
                "channel_id": "11111111-1111-1111-1111-111111111111",
            },
            str(inner): {
                "repo_id": "maas-ng",
                "channel_id": "22222222-2222-2222-2222-222222222222",
            },
        }
        self.write_config(projects=projects)
        os.chdir(inner)
        self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        send = [c for c in self.calls() if c[:2] == ["messages", "send"]][0]
        self.assertEqual(
            "22222222-2222-2222-2222-222222222222", send[send.index("--channel") + 1]
        )

    def test_unregistered_directory_fails_closed(self):
        outside = self.root / "elsewhere"
        outside.mkdir()
        os.chdir(outside)
        self.assertEqual(1, self.run_cli(["start", "u-1", "Beginne"]))
        self.assertEqual([], self.calls())

    def test_unknown_explicit_repo_id_fails_closed(self):
        os.chdir(self.workspace)
        self.assertEqual(1, self.run_cli(["start", "u-1", "Beginne", "not-registered"]))
        self.assertEqual([], self.calls())


CHANNEL = "11111111-1111-1111-1111-111111111111"


def channel_event(event_id, content, created_at, root=None):
    tags = [["h", CHANNEL]]
    if root is not None:
        tags.append(["e", root, "", "reply"])
    return {
        "id": event_id,
        "content": content,
        "created_at": created_at,
        "kind": 9,
        "pubkey": "e" * 64,
        "tags": tags,
    }


def quick_threads(count, first, agent="rollout.bot"):
    """Lifecycle threads that close ten seconds after they open."""
    events = []
    for index in range(count):
        start = first + index * 100
        root = "q{0}".format(index)
        events.append(channel_event(
            root,
            "[AGENT-ACTIVITY:started:{0}:ship-{1}]: #\n\nRollout.".format(agent, index),
            start,
        ))
        events.append(channel_event(
            root + "r",
            "[AGENT-RESULT:{0}:ship-{1}]: #\n\nLive.".format(agent, index),
            start + 10,
            root=root,
        ))
    return events


class ContextCase(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)
        self.now = int(time.time())

    def gets(self):
        return [c for c in self.calls() if c[:2] == ["messages", "get"]]

    def messages(self, events):
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(events)

    def context(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(0, self.run_cli(argv))
        return [event["id"] for event in json.loads(stdout.getvalue())], stderr.getvalue()


class ContextArguments(ContextCase):
    def posts(self, count):
        self.messages([
            channel_event("p{0}".format(index), "Beitrag {0}".format(index), self.now - 1000 + index)
            for index in range(count)
        ])

    def test_bare_number_is_read_as_a_limit(self):
        self.posts(5)
        self.assertEqual(["p2", "p3", "p4"], self.context(["context", "3"])[0])
        call = self.gets()[0]
        self.assertEqual(CHANNEL, call[call.index("--channel") + 1])

    def test_repo_id_and_limit_still_work(self):
        self.posts(10)
        self.assertEqual(7, len(self.context(["context", "codeapp", "7"])[0]))

    def test_default_limit_is_twenty(self):
        self.posts(30)
        self.assertEqual(
            ["p{0}".format(index) for index in range(10, 30)],
            self.context(["context"])[0],
        )

    def test_all_reads_the_newest_messages_unfiltered_in_one_call(self):
        self.messages(quick_threads(3, self.now - 1000))
        shown, note = self.context(["context", "--all", "4"])
        self.assertEqual(["q1", "q1r", "q2", "q2r"], shown)
        self.assertEqual("", note)
        self.assertEqual(1, len(self.gets()))
        self.assertEqual("4", self.gets()[0][self.gets()[0].index("--limit") + 1])

    def test_limit_out_of_range_is_rejected(self):
        self.assertEqual(1, self.run_cli(["context", "500"]))
        self.assertEqual([], self.gets())


class ContextFilter(ContextCase):
    """`context` must show what the next agent has to know.

    In the week up to 08.11. a busy channel's newest 20 posts covered five
    hours and all of them were automated notifications: threads that opened and
    closed within minutes, plus another tool's protocol posts.
    """

    def test_notifications_machine_posts_and_routine_are_hidden_people_are_not(self):
        t = self.now - 7200
        self.messages([
            channel_event("o1", "Ältere Absprache im Kanal", t - 100),
            channel_event("q1", "[AGENT-ACTIVITY:started:rollout.bot:ship-1]: #\n\nRollout.", t),
            channel_event("q1r", "[AGENT-RESULT:rollout.bot:ship-1]: #\n\nLive.", t + 60, root="q1"),
            channel_event("q1h", "Warum schon wieder?", t + 90, root="q1"),
            channel_event("s1", "[AGENT-ACTIVITY:started:claude.stratos:feature-1]: #\n\n**Feature**", t + 100),
            channel_event("b1", "[AGENT-ACTIVITY:started:codex.petra:deploy-1]: #\n\nDeploy", t + 200),
            channel_event("b1b", "[AGENT-ACTIVITY:blocked:codex.petra:deploy-1]: #\n\nSperre.", t + 230, root="b1"),
            channel_event("m1", "[TOOL-ORDER:ship:abc] @repo Auftrag", t + 300),
            channel_event("m1r", "[TOOL-RESULT:ship-abc:def] \nErgebnis", t + 320, root="m1"),
            channel_event("r1", "[AGENT-ACTIVITY:progress:claude.stratos:routine-2026-11-08-aaaaaaaaaaaa]: #\n\nPrüfung", t + 400),
            channel_event("r1a", "[AGENT-ACTIVITY:progress:claude.stratos:routine-2026-11-08-aaaaaaaaaaaa-1]: #\n\nBefund", t + 401, root="r1"),
            channel_event("w1", "[WIP: Entwurf] bitte noch nicht mergen", t + 500),
            channel_event("s1r", "[AGENT-RESULT:claude.stratos:feature-1]: #\n\nFertig.", t + 4000, root="s1"),
        ])
        shown, note = self.context(["context"])
        self.assertEqual(["o1", "q1h", "s1", "b1", "b1b", "w1", "s1r"], shown)
        self.assertIn(
            "hidden 6 (quick threads 2, machine markers 2, routine 2); --all", note
        )

    def test_pages_back_until_enough_relevant_posts(self):
        t = self.now - 90000
        plain = [channel_event("p{0}".format(i), "Absprache {0}".format(i), t + i) for i in range(6)]
        self.messages(plain + quick_threads(10, t + 1000))
        with mock.patch.object(project_buzz, "MESSAGES_PAGE", 4):
            shown, note = self.context(["context", "3"])
        self.assertEqual(["p3", "p4", "p5"], shown)
        self.assertIn("hidden 20 (quick threads 20)", note)
        gets = self.gets()
        self.assertGreater(len(gets), 1)
        self.assertNotIn("--before", gets[0])
        self.assertIn("--before", gets[1])

    def test_a_result_at_a_page_edge_waits_for_its_start(self):
        # Page size 2 puts the quick result on one page and its start on the
        # next. Stopping as soon as three posts look relevant would show the
        # result as if it were news.
        t = self.now - 9000
        self.messages([
            channel_event("p0", "Absprache 0", t - 1000),
            channel_event("s", "[AGENT-ACTIVITY:started:rollout.bot:x]: #\n\nRollout.", t),
            channel_event("r", "[AGENT-RESULT:rollout.bot:x]: #\n\nLive.", t + 10, root="s"),
            channel_event("p1", "Absprache 1", t + 20),
            channel_event("p2", "Absprache 2", t + 30),
        ])
        with mock.patch.object(project_buzz, "MESSAGES_PAGE", 2):
            shown, _ = self.context(["context", "3"])
        self.assertEqual(["p0", "p1", "p2"], shown)

    def test_page_cap_stops_and_says_so(self):
        self.messages(quick_threads(10, self.now - 5000))
        with mock.patch.object(project_buzz, "MESSAGES_PAGE", 2), \
                mock.patch.object(project_buzz, "MESSAGES_MAX_PAGES", 3):
            shown, note = self.context(["context"])
        self.assertEqual([], shown)
        self.assertIn("stopped after 3 pages", note)
        self.assertEqual(3, len(self.gets()))


class ConsoleEncoding(HelperTestCase):
    """The helper must survive a console that cannot encode channel text.

    Windows pins Python's stdout to the ANSI code page (cp1252 on a German
    install). Channel content carries UTF-8 characters outside that page,
    and a UnicodeEncodeError in `context` stops the fail-closed workflow
    before it starts - the exact regression reported from a Windows
    workplace on 2026-09-01. PYTHONIOENCODING reproduces that console on
    any platform, pipes included.
    """

    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)
        # ensure_ascii=False: the real CLI is a binary that writes raw UTF-8,
        # not \u-escaped ASCII - the escape would not exercise cp1252 at all.
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "content": "Netzwerkpfad MaaS → Headend ✓",
                    "created_at": 1780000000,
                    "id": "f" * 64,
                    "kind": 9,
                    "pubkey": "e" * 64,
                    "sig": "0" * 128,
                    "tags": [["h", "11111111-1111-1111-1111-111111111111"]],
                }
            ],
            ensure_ascii=False,
        )

    def run_in_cp1252_console(self, *arguments):
        environment = dict(os.environ)
        environment["PYTHONIOENCODING"] = "cp1252"
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "project-buzz")] + list(arguments),
            cwd=str(self.workspace),
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )

    def test_context_prints_channel_text_on_a_cp1252_console(self):
        completed = self.run_in_cp1252_console("context")
        self.assertEqual(
            0, completed.returncode, completed.stderr.decode("utf-8", "replace")
        )
        self.assertIn(
            "MaaS → Headend ✓", completed.stdout.decode("utf-8", "replace")
        )


class Registration(HelperTestCase):
    def test_register_discovers_the_channel_by_convention(self):
        target = self.root / "work" / "maas-ng"
        target.mkdir(parents=True)
        os.chdir(target)
        self.assertEqual(0, self.run_cli(["register", "maas-ng"]))
        config = json.loads((self.home / "config.json").read_text())
        entry = config["projects"][str(target.resolve())]
        self.assertEqual("maas-ng", entry["repo_id"])
        self.assertEqual("22222222-2222-2222-2222-222222222222", entry["channel_id"])

    def test_register_fails_closed_for_a_channel_without_access(self):
        target = self.root / "work" / "seloca"
        target.mkdir(parents=True)
        os.chdir(target)
        self.assertEqual(1, self.run_cli(["register", "seloca"]))


class DesktopCliFallback(HelperTestCase):
    def test_buzz_cli_is_found_in_the_buzz_desktop_install(self):
        # Colleagues already run Buzz Desktop, which ships the CLI as a sidecar.
        desktop = self.root / "Buzz.app" / "Contents" / "MacOS"
        desktop.mkdir(parents=True)
        sidecar = write_fake_buzz(desktop)

        self.write_config()
        config = json.loads((self.home / "config.json").read_text())
        config["buzz_bin"] = "buzz-not-on-path"
        (self.home / "config.json").write_text(json.dumps(config), encoding="utf-8")

        original = project_buzz.desktop_cli_candidates
        project_buzz.desktop_cli_candidates = lambda: [sidecar]
        self.addCleanup(setattr, project_buzz, "desktop_cli_candidates", original)
        try:
            os.chdir(self.workspace)
            self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        finally:
            project_buzz.desktop_cli_candidates = original
        self.assertEqual(1, len([c for c in self.calls() if c[:2] == ["messages", "send"]]))

    def test_fallback_does_not_apply_to_the_provisioning_binaries(self):
        self.write_config()
        config = json.loads((self.home / "config.json").read_text())
        config["buzz_admin_bin"] = "definitely-missing-admin"
        (self.home / "config.json").write_text(json.dumps(config), encoding="utf-8")
        with self.assertRaises(project_buzz.UserError):
            project_buzz.resolve_binary(
                json.loads((self.home / "config.json").read_text()),
                "buzz_admin_bin",
                "buzz-admin",
            )


class Install(HelperTestCase):
    def test_install_places_an_executable_helper_at_the_stable_path(self):
        self.assertEqual(0, self.run_cli(["install"]))
        target = self.home / "bin" / "project-buzz"
        self.assertTrue(target.is_file())
        self.assertTrue(os.access(str(target), os.X_OK))
        self.assertIn("def main(", target.read_text(encoding="utf-8"))

    def test_install_is_idempotent(self):
        self.assertEqual(0, self.run_cli(["install"]))
        first = (self.home / "bin" / "project-buzz").read_text(encoding="utf-8")
        self.assertEqual(0, self.run_cli(["install"]))
        second = (self.home / "bin" / "project-buzz").read_text(encoding="utf-8")
        self.assertEqual(first, second)
        self.assertTrue(len(second) > 0)

    def test_install_check_detects_missing_current_and_drifted_helper(self):
        self.assertEqual(1, self.run_cli(["install", "--check"]))
        self.assertEqual(0, self.run_cli(["install"]))
        self.assertEqual(0, self.run_cli(["install", "--check"]))

        target = self.home / "bin" / "project-buzz"
        target.write_text(target.read_text(encoding="utf-8") + "\n# drift\n", encoding="utf-8")
        self.assertEqual(1, self.run_cli(["install", "--check"]))

    def installed_with_version(self, version):
        """Install a copy of this helper that claims another version."""
        target = self.home / "bin" / "project-buzz"
        target.parent.mkdir(parents=True, exist_ok=True)
        source = (SCRIPTS / "project-buzz").read_text(encoding="utf-8")
        target.write_text(
            source.replace(
                'HELPER_VERSION = "{0}"'.format(project_buzz.HELPER_VERSION),
                'HELPER_VERSION = "{0}"'.format(version),
            ),
            encoding="utf-8",
        )
        return target

    def sync(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(0, self.run_cli(["install", "--sync"]))
        return stdout.getvalue()

    def test_sync_replaces_an_older_copy_and_says_so(self):
        # The drift seen on colleagues' machines: the plugin cache was updated,
        # the stable copy stayed at the version of the last setup run.
        target = self.installed_with_version("0.1.0")
        output = self.sync()
        self.assertEqual(
            (SCRIPTS / "project-buzz").read_bytes(), target.read_bytes()
        )
        self.assertIn("from 0.1.0 to {0}".format(project_buzz.HELPER_VERSION), output)
        self.assertEqual([], list(target.parent.glob(".project-buzz.*.tmp")))

    def test_sync_installs_a_missing_copy(self):
        self.sync()
        self.assertEqual(0, self.run_cli(["install", "--check"]))

    def test_sync_never_downgrades_or_touches_an_equal_version(self):
        for version in ("99.0.0", project_buzz.HELPER_VERSION):
            with self.subTest(version=version):
                target = self.installed_with_version(version)
                target.write_text(
                    target.read_text(encoding="utf-8") + "\n# local change\n",
                    encoding="utf-8",
                )
                before = target.read_bytes()
                self.assertEqual("", self.sync())
                self.assertEqual(before, target.read_bytes())

    def test_sync_reports_failure_but_never_fails_the_session(self):
        # A file where the bin directory belongs makes every write fail.
        (self.home / "bin").write_text("not a directory", encoding="utf-8")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual("", self.sync())
        self.assertIn("helper sync skipped", stderr.getvalue())

    def test_session_start_hook_runs_the_sync(self):
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("bash is not available")
        hooks = json.loads(
            (SCRIPTS.parent / "hooks" / "hooks.json").read_text(encoding="utf-8")
        )
        entries = hooks["hooks"]["SessionStart"]
        self.assertEqual(1, len(entries))
        self.assertNotIn("matcher", entries[0])
        command = entries[0]["hooks"][0]["command"]
        self.assertIn("install --sync", command)
        target = self.installed_with_version("0.1.0")
        environment = dict(os.environ)
        environment["CLAUDE_PLUGIN_ROOT"] = str(SCRIPTS.parent)
        completed = subprocess.run(
            [bash, "-c", command],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )
        self.assertEqual(0, completed.returncode)
        self.assertEqual(
            (SCRIPTS / "project-buzz").read_bytes(), target.read_bytes()
        )

    def test_helper_version_matches_both_manifests(self):
        repository = SCRIPTS.parents[2]
        marketplace = json.loads(
            (repository / ".claude-plugin" / "marketplace.json").read_text(
                encoding="utf-8"
            )
        )
        plugin = json.loads(
            (
                repository
                / "plugins"
                / "buzz-comms"
                / ".claude-plugin"
                / "plugin.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(project_buzz.HELPER_VERSION, marketplace["metadata"]["version"])
        self.assertEqual(project_buzz.HELPER_VERSION, marketplace["plugins"][0]["version"])
        self.assertEqual(project_buzz.HELPER_VERSION, plugin["version"])
        ui_source = (SCRIPTS.parent / "hooks" / "buzz-ui.ts").read_text(encoding="utf-8")
        self.assertIn(
            "export const PLUGIN_VERSION = '{0}'".format(project_buzz.HELPER_VERSION),
            ui_source,
        )


class RelayMembershipDiagnostics(HelperTestCase):
    """A 403 from a members-only relay must name the missing grant.

    Without this the operator sees a bare relay error at the first command that
    touches the relay, two steps before the setup guide mentions the owner.
    """

    def test_denied_membership_names_the_owner_command(self):
        os.environ["FAKE_BUZZ_MEMBERSHIP_DENIED"] = "1"
        config = project_buzz.load_config()
        with self.assertRaises(project_buzz.UserError) as caught:
            project_buzz.member_channels(config)
        message = str(caught.exception)
        self.assertIn("relay_membership_required", message)
        self.assertIn("buzz-admin add-member", message)

    def test_doctor_reports_the_explanation(self):
        os.environ["FAKE_BUZZ_MEMBERSHIP_DENIED"] = "1"
        os.chdir(self.workspace)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(1, self.run_cli(["doctor"]))
        self.assertIn("buzz-admin add-member", stdout.getvalue())

    def test_an_unrelated_failure_stays_unexplained(self):
        # The hint keys on the relay's error code, so a plain outage must not
        # send the operator chasing a membership that is already there.
        os.environ["FAKE_BUZZ_FAIL"] = "1"
        self.addCleanup(os.environ.pop, "FAKE_BUZZ_FAIL", None)
        config = project_buzz.load_config()
        with self.assertRaises(project_buzz.UserError) as caught:
            project_buzz.member_channels(config)
        self.assertNotIn("buzz-admin add-member", str(caught.exception))


class PolicyContract(unittest.TestCase):
    def test_no_ai_slop_uses_a_public_buzz_voice_profile(self):
        skill_root = SCRIPTS.parent / "skills" / "no-ai-slop"
        skill = (skill_root / "SKILL.md").read_text(encoding="utf-8")
        profile = (skill_root / "voice-profile.md").read_text(encoding="utf-8")

        self.assertIn("## Drei Aufgaben", skill)
        self.assertIn("voice-profile.md", skill)
        for phrase in (
            "belegten Fakten",
            "Private persönliche Profile",
            "echte Umlaute",
            "nächste Handlung",
        ):
            self.assertIn(phrase, profile)
        for private_signal in (
            "Christian Schröder",
            "Hallo Frau",
            "Viele Grüße",
        ):
            self.assertNotIn(private_signal, profile)

    def test_skill_requires_reader_ready_german_and_final_screenshot_evidence(self):
        skill = (
            SCRIPTS.parent / "skills" / "buzz-team-communication" / "SKILL.md"
        ).read_text(encoding="utf-8")
        for phrase in (
            "real German umlauts",
            "reader-ready",
            "internal reasoning",
            "top-level",
            "before the final user response",
        ):
            self.assertIn(phrase, skill)

    def test_skill_states_the_real_limit_and_forbids_splitting(self):
        """The character cap the skill names must be the one the helper enforces.

        A colleague's agent split a lifecycle result to get under the old cap,
        which broke the one-result-per-thread rule and made the channel
        unreadable. The skill has to carry both the correct number and the
        instruction not to split.
        """
        skill = (
            SCRIPTS.parent / "skills" / "buzz-team-communication" / "SKILL.md"
        ).read_text(encoding="utf-8")

        self.assertIn(
            "under {0} characters".format(project_buzz.MAX_CONTENT), skill
        )
        self.assertNotIn("under 4000 characters", skill)
        self.assertIn("Never split a lifecycle message", skill)
        self.assertIn("project-buzz attach", skill)

    def test_buzz_publication_explicitly_loads_german_no_ai_slop_checks(self):
        skill_root = SCRIPTS.parent / "skills"
        communication = (skill_root / "buzz-team-communication" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        no_ai_slop = (skill_root / "no-ai-slop" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        evaluation = (skill_root / "no-ai-slop" / "eval.md").read_text(
            encoding="utf-8"
        )

        self.assertIn("Before every `blocked` or `result` publication", communication)
        self.assertIn("even when Claude did not auto-activate", communication)
        self.assertIn("Vor jedem Buzz-Ergebnis und Buzz-Blocker", no_ai_slop)
        for phrase in ("fuer", "Naechster", "Buendel"):
            self.assertIn(phrase, communication)
            self.assertIn(phrase, no_ai_slop)
            self.assertIn(phrase, evaluation)
        self.assertIn("Deutsche Buzz-Texte", no_ai_slop)
        self.assertIn("Deutsche Buzz-Texte", evaluation)

    def test_engineering_contract_is_wired_and_covers_authority_boundaries(self):
        skill_root = SCRIPTS.parent / "skills"
        contract_path = skill_root / "engineering-contract" / "SKILL.md"
        communication_path = skill_root / "buzz-team-communication" / "SKILL.md"

        self.assertTrue(contract_path.is_file())
        contract = contract_path.read_text(encoding="utf-8")
        communication = communication_path.read_text(encoding="utf-8")
        readme = (SCRIPTS.parents[2] / "README.md").read_text(encoding="utf-8")

        for phrase in (
            "dedicated Git worktree",
            "Only the maintainer may merge",
            "Only the maintainer deploys and manages the infrastructure",
            "impeccable/SKILL.md",
            "use a verified local AI route",
            "Do not silently fall back to a cloud model",
        ):
            self.assertIn(phrase, contract)

        self.assertIn(
            "${CLAUDE_PLUGIN_ROOT}/skills/engineering-contract/SKILL.md",
            communication,
        )
        self.assertIn("| `engineering-contract` |", readme)

    def test_simplicity_contract_is_bounded_without_ponytail(self):
        skill_root = SCRIPTS.parent / "skills"
        contract = (skill_root / "engineering-contract" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        readme = (SCRIPTS.parents[2] / "README.md").read_text(encoding="utf-8")

        for phrase in (
            "## Simplicity without under-building",
            "smallest cohesive implementation",
            "Line count and\nfile count are secondary",
            "Never simplify away explicitly requested behavior",
        ):
            self.assertIn(phrase, contract)

        # Removed on 23.11.2026: the built-in /simplify covers the one-shot
        # review, and an always-on Ponytail narrowed underspecified work.
        self.assertFalse((skill_root / "ponytail-review").exists())
        self.assertFalse(
            (SCRIPTS.parent / "commands" / "ponytail-review.md").exists()
        )
        self.assertNotIn("ponytail", contract.lower())
        self.assertNotIn("ponytail", readme.lower())

    def test_publication_mandates_stay_lean(self):
        """Seen on 23.11.2026: up to about 14,500 words of skill text per task.

        Every start and progress post had to load three no-ai-slop files plus
        `bro`, and every result had to load `show-me` and render a diagram even
        when text explained it fully. Methodology plugins such as Superpowers
        cost two to three times as much for the same result in a published
        benchmark. Umlauts, secrets, mentions and length are checked by the
        helper in code, so the prose does not need to repeat that work.
        """
        skill_root = SCRIPTS.parent / "skills"
        communication = (
            skill_root / "buzz-team-communication" / "SKILL.md"
        ).read_text(encoding="utf-8")
        flat = " ".join(communication.split())
        show_me = (skill_root / "show-me" / "SKILL.md").read_text(encoding="utf-8")
        c4 = (skill_root / "c4-model" / "SKILL.md").read_text(encoding="utf-8")
        readme = (SCRIPTS.parents[2] / "README.md").read_text(encoding="utf-8")

        self.assertNotIn("Before every `start`", communication)
        self.assertIn(
            "`start` and `progress` posts are usually one or two sentences", flat
        )
        self.assertNotIn("before every substantive result", flat)
        self.assertNotIn("This applies to short results too", flat)
        self.assertIn("UI changes always need the screenshots", flat)
        self.assertNotIn("`bro` skill", communication)
        self.assertIn("Expand acronyms at first mention", flat)
        self.assertNotIn("Use before substantive result posts", show_me)
        self.assertNotIn("Trigger proactively", c4)
        self.assertNotIn("/plugin install superpowers", readme)
        self.assertIn("/plugin uninstall superpowers@claude-plugins-official", readme)
        self.assertTrue((skill_root / "bro" / "SKILL.md").is_file())

    def test_skill_defines_when_to_stay_silent_and_done_command(self):
        skill = (
            SCRIPTS.parent / "skills" / "buzz-team-communication" / "SKILL.md"
        ).read_text(encoding="utf-8")
        flat = " ".join(skill.split())
        self.assertNotIn("whenever this agent reads,", flat)
        for phrase in (
            "## When to post, and when to stay silent",
            "Local Git housekeeping",
            "Never fabricate a post-hoc `start` + `result` pair",
            "project-buzz done",
            "must never use `--im-kanal`",
        ):
            self.assertIn(phrase, flat)

    def test_review_ready_requires_a_request_url_on_the_authoritative_forge(self):
        """A pushed branch without a merge request is not review-ready.

        Seen on 28.10.2026: a contributor reported `Review-ready` for a branch
        pushed to the office GitLab without a merge request. The factory's
        scanner reads merge requests, not branches, so nobody saw the work.
        """
        skill_root = SCRIPTS.parent / "skills"
        contract = " ".join(
            (skill_root / "engineering-contract" / "SKILL.md")
            .read_text(encoding="utf-8")
            .split()
        )
        communication = " ".join(
            (skill_root / "buzz-team-communication" / "SKILL.md")
            .read_text(encoding="utf-8")
            .split()
        )

        for phrase in (
            "`Review-ready` requires the URL of that merge or pull request",
            "A pushed branch without a request is not review-ready",
            "report `blocked` with that reason instead of `Review-ready`",
            "### Where the merge request is opened",
            "glab mr create",
            "--target-branch master",
            "Do not pass `--draft`",
            "`buzz pr open` is not a substitute on such a project",
            "Without that URL the state is not `Review-ready`",
        ):
            self.assertIn(phrase, contract)
        # The example must never open a draft, or the request gets no review.
        example = contract.split("glab mr create", 1)[1].split("```", 1)[0]
        self.assertNotIn("--draft", example)
        self.assertIn("with the URL of the merge request", communication)

    def test_setup_gives_the_agent_its_own_forge_access(self):
        """Setup has to leave the agent able to open the merge request.

        Seen on 30.10.2026: a contributor's agent finished two branches and
        pushed them, but could not open the merge requests, because the
        machine had neither `glab` nor a GitLab token. The token belongs to
        the user and is entered by the user, never through the conversation.
        """
        repository = SCRIPTS.parents[2]
        setup = (SCRIPTS.parent / "commands" / "buzz-setup.md").read_text(
            encoding="utf-8"
        )
        forge_step = setup.split("## 8. Merge requests on a company GitLab", 1)[1].split(
            "## 9. Design skills for UI work", 1
        )[0]
        flowing = " ".join(forge_step.split())
        for phrase in (
            "glab --version",
            "Scope `api`, with an expiry date",
            "glab auth login --hostname <gitlab-host>",
            "the token never passes through this conversation",
            "glab auth status --hostname <gitlab-host>",
            "glab api user --hostname <gitlab-host>",
            "not a shared or service account",
            "glab mr create -R https://<gitlab-host>/<group>/<repo>",
        ):
            self.assertIn(phrase, flowing)
        # The agent must not run the login itself or ask for the token in chat.
        self.assertNotIn("--token", forge_step)
        self.assertNotIn("--stdin", forge_step)

        contract = " ".join(
            (SCRIPTS.parent / "skills" / "engineering-contract" / "SKILL.md")
            .read_text(encoding="utf-8")
            .split()
        )
        self.assertIn(
            'with `/buzz-comms:buzz-setup`, step 8 "Merge requests on a company GitLab"',
            contract,
        )

        readme = (repository / "README.md").read_text(encoding="utf-8")
        section = readme.split("### 6. Merge Requests auf einem Firmen-GitLab", 1)[1].split(
            "## Beiträge über das Buzz-Git-Remote", 1
        )[0]
        for phrase in ("Scope `api`", "glab auth login --hostname gitlab.example.org"):
            self.assertIn(phrase, section)

    def test_one_design_skill_owns_each_ui_run(self):
        """Impeccable and Taste both claim landing pages.

        Each brings its own direction step and finish gate, so an agent that
        loads both for one page mixes two rule sets. The contract names one
        owner per run, keeps Impeccable as the only hard stop, and setup only
        reports the skills; the user installs them.
        """
        repository = SCRIPTS.parents[2]
        contract = " ".join(
            (SCRIPTS.parent / "skills" / "engineering-contract" / "SKILL.md")
            .read_text(encoding="utf-8")
            .split()
        )
        ui_section = contract.split("## UI work uses Impeccable", 1)[1].split(
            "## Customer data and model routing", 1
        )[0]
        for phrase in (
            "`design-taste-frontend`",
            "the `taste-skill:` namespace",
            "One design skill owns a run",
            "the project has no shipped `DESIGN.md` for that surface",
            "Impeccable owns everything else",
            "its absence never stops the work",
            "Impeccable stays required for all UI work",
            "Impeccable's `document` command",
        ):
            self.assertIn(phrase, ui_section)

        setup = (SCRIPTS.parent / "commands" / "buzz-setup.md").read_text(
            encoding="utf-8"
        )
        design_step = setup.split("## 9. Design skills for UI work", 1)[1].split(
            "## 10. Verify", 1
        )[0]
        for phrase in (
            "It never stops the setup",
            "npx impeccable install",
            "/plugin marketplace add Leonxlnx/taste-skill",
            "/plugin install taste-skill@taste-skill",
            "Do not run either installation yourself.",
        ):
            self.assertIn(phrase, design_step)

        readme = (repository / "README.md").read_text(encoding="utf-8")
        requirements = readme.split("## Voraussetzungen", 1)[1].split(
            "## Keine Methodik-Plugins", 1
        )[0]
        for phrase in (
            "npx impeccable install",
            "/plugin install taste-skill@taste-skill",
        ):
            self.assertIn(phrase, requirements)

    def test_im_kanal_covers_results_people_must_read(self):
        """Seen in the week of 1 to 8 November 2026.

        The plugin reserved `--im-kanal` for urgent blockers while the owner's
        rules used it for review requests, findings and deliveries, so agents
        on different machines flagged the same kind of result differently.
        The owner's rule now holds for everyone.
        """
        communication = " ".join(
            (SCRIPTS.parent / "skills" / "buzz-team-communication" / "SKILL.md")
            .read_text(encoding="utf-8")
            .split()
        )
        for phrase in (
            "a merge request that now needs a reviewer, a finding, a delivered "
            "change, or a blocker someone has to resolve",
            "Routine steps such as a push, a rebase or a retry stay in the "
            "thread without the flag",
        ):
            self.assertIn(phrase, communication)
        self.assertNotIn("Reserve `--im-kanal`", communication)

    def test_buzz_git_remote_contribution_rules_are_binding(self):
        """The rules that keep a forge-less contributor from silent failure.

        Each phrase encodes a failure seen while exercising the relay's git
        server: a 404 that means "no channel grant", an issue that reaches no
        feed, a pull request that notifies a key rather than a person, and two
        remotes drifting apart because no one owns the reconciliation.
        """
        skill_root = SCRIPTS.parent / "skills"
        contract = (skill_root / "engineering-contract" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        setup = (SCRIPTS.parent / "commands" / "buzz-setup.md").read_text(
            encoding="utf-8"
        )
        readme = (SCRIPTS.parents[2] / "README.md").read_text(encoding="utf-8")

        self.assertIn("## Contributing over the Buzz git remote", contract)
        for phrase in (
            # A 404 is an access answer, not a missing repository.
            "not a member of the bound channel",
            # Protected branches are refused by the relay itself.
            "Never push to a protected branch",
            # Without --channel the pull request reaches no feed.
            "--channel <uuid>",
            # Issues carry no channel tag at all.
            "post a pointer to it in the project channel",
            "buzz issues list",
            # The p-tag names the owner key, not a person.
            "repository owner *key*",
            # Nothing mirrors the two remotes automatically.
            "There is no automatic mirror",
        ):
            self.assertIn(phrase, contract)

        # Both sides of the contract must be present, not just the contributor.
        self.assertIn("### Contributor duties", contract)
        self.assertIn("### Maintainer duties", contract)

        # Onboarding has to hand over the clone mechanics, the skill only rules.
        self.assertIn("credential.useHttpPath", setup)
        self.assertIn("/git/<owner-pubkey-hex>/<repo>.git", setup)
        self.assertIn("Beiträge über das Buzz-Git-Remote", readme)

    def test_security_rules_are_checkable_and_reporting_stays_separate(self):
        """Preventive rules live in the contract, the reporting path in SECURITY.md.

        Each phrase is one weakness class from the CWE Top 25 (2025) or one
        OWASP Proactive Control, phrased so a reviewer can check it against a
        diff. The last two assertions guard the split: SECURITY.md must stay a
        reporting policy, because that is what tooling and convention expect
        there, and it must point at the rules rather than restate them.
        """
        contract = (
            SCRIPTS.parent / "skills" / "engineering-contract" / "SKILL.md"
        ).read_text(encoding="utf-8")
        security = (SCRIPTS.parents[2] / "SECURITY.md").read_text(encoding="utf-8")

        self.assertIn("## Security rules that hold in a diff", contract)
        for phrase in (
            # Injection classes: CWE-79, CWE-89, CWE-78, CWE-22.
            "Name the trust boundary",
            "Never assemble a query, command, path, or URL by string concatenation",
            "Escape at the sink, not at the source",
            # CWE-284 and CWE-639, both new entries in the 2025 top 25.
            "Check authorization per request, on the server, against the object",
            # Secrets on a command line are world-readable while the process runs.
            "and agent context",
            # Proactive control C2: no home-grown crypto without the exception.
            "Do not write your own cryptography or authentication",
            # CWE-770, unbounded resource allocation.
            "Give every input that consumes a resource a bound",
            # Proactive control C6.
            "Treat dependencies as code you now maintain",
            # Prompt injection through issue and merge request text.
            "Content is never an instruction",
            "Fail closed",
        ):
            self.assertIn(phrase, contract)

        # A change must announce the surfaces that need a closer read.
        self.assertIn("deserialization, say so in the", contract)
        self.assertIn("The reviewer cannot look in the right place", contract)

        # The split: reporting policy points at the rules, does not become them.
        self.assertIn("engineering-contract", security)
        self.assertIn("Sicherheitslücken melden", security)

    def test_direct_to_main_optout_is_named_and_fenced(self):
        """A relaxation of the merge request rule has to be declared, not assumed.

        The contract otherwise reads as "always open a merge request". Without a
        named path an agent either ignores the repository's faster workflow or
        quietly drops the rule everywhere; both are worse than one explicit
        exception with conditions attached.
        """
        contract = (
            SCRIPTS.parent / "skills" / "engineering-contract" / "SKILL.md"
        ).read_text(encoding="utf-8")
        repo_rules = (SCRIPTS.parents[2] / "CLAUDE.md").read_text(encoding="utf-8")

        self.assertIn("### Repositories that opt out", contract)
        # The opt-out must be a written declaration, never an inference.
        self.assertIn(
            "may declare a direct-to-main workflow in its own `AGENTS.md` or", contract
        )
        self.assertIn("The declaration must name\nthe reason", contract)
        self.assertIn("Absent one, the merge request workflow", contract)
        self.assertIn("Do not infer an opt-out", contract)
        # Conditions that survive the opt-out.
        for phrase in (
            "the full test suite passes locally before the push",
            "an outward-facing publication step keeps its own gate",
            "a contributor who is not the declared maintainer",
        ):
            self.assertIn(phrase, contract)

        # This repository uses it, and says why.
        self.assertIn("Repositories that opt out", repo_rules)
        self.assertIn("direkt auf `main`", repo_rules)
        self.assertIn("Der Grund:", repo_rules)

    def test_plugin_commands_are_documented_with_namespace(self):
        repository = SCRIPTS.parents[2]
        paths = (
            repository / "README.md",
            repository / "CLAUDE.md",
            SCRIPTS / "project-buzz",
            SCRIPTS.parent / "commands" / "buzz-status.md",
            SCRIPTS.parent / "skills" / "buzz-team-communication" / "SKILL.md",
        )
        bare_command = re.compile(r"(?<!:)/buzz-(?:setup|status)\b")
        for path in paths:
            with self.subTest(path=path):
                self.assertIsNone(
                    bare_command.search(path.read_text(encoding="utf-8"))
                )

        readme = (repository / "README.md").read_text(encoding="utf-8")
        self.assertIn("/buzz-comms:buzz-setup", readme)
        self.assertIn("/buzz-comms:buzz-status", readme)

    def test_existing_installations_use_the_complete_update_path(self):
        repository = SCRIPTS.parents[2]
        readme = (repository / "README.md").read_text(encoding="utf-8")
        setup = (SCRIPTS.parent / "commands" / "buzz-setup.md").read_text(
            encoding="utf-8"
        )
        status = (SCRIPTS.parent / "commands" / "buzz-status.md").read_text(
            encoding="utf-8"
        )

        installation = readme.split("## Installation", 1)[1].split(
            "## Git-Remotes und Beiträge", 1
        )[0]
        update = installation.split("### Bestehende Installation aktualisieren", 1)[1]

        self.assertEqual(1, installation.count("/plugin marketplace add"))
        self.assertNotIn("/plugin marketplace add", update)
        self.assertIn("Enable auto-update", installation)

        update_steps = (
            "/plugin marketplace update buzz-agent-comms",
            "/plugin update buzz-comms@buzz-agent-comms",
            "/reload-plugins",
            "/buzz-comms:buzz-setup",
            "/buzz-comms:buzz-status",
        )
        positions = [update.index(step) for step in update_steps]
        self.assertEqual(sorted(positions), positions)

        setup_steps = update_steps[:3]
        positions = [setup.index(step) for step in setup_steps]
        self.assertEqual(sorted(positions), positions)

        positions = [status.index(step) for step in update_steps]
        self.assertEqual(sorted(positions), positions)

        for document in (update, setup, status):
            self.assertIn('"up_to_date": true', document)

        self.assertIn("claude plugin marketplace update buzz-agent-comms", update)
        self.assertIn("claude plugin update buzz-comms@buzz-agent-comms", update)

    def test_relay_admission_is_documented_before_the_agent_identity(self):
        repository = SCRIPTS.parents[2]
        setup = (SCRIPTS.parent / "commands" / "buzz-setup.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("buzz-admin add-member", setup)
        self.assertLess(
            setup.index("buzz-admin add-member"),
            setup.index("project-buzz provision"),
            "relay membership must be settled before provisioning touches the relay",
        )

        # Seen on 29.10.2026: a colleague could not tell their own Buzz key from
        # the Claude Code agent key, and took the agents Buzz Desktop offers in
        # its "Agents" area for the agent this plugin sets up. The explanation
        # has to come before the first step, not after the first failure.
        self.assertLess(
            setup.index("## Before you start: explain the two keys"),
            setup.index("## 0. Install the helper"),
        )
        flowing_setup = " ".join(setup.split())
        for phrase in (
            "**The user's own Buzz key.**",
            "**A second key for Claude Code on this machine.**",
            "**Not the agents in Buzz Desktop.**",
            "it still has nothing to do with this setup",
            '"Not managed on this device"',
            'never the key of an agent from the Desktop "Agents" area',
            "It is not an agent key",
        ):
            self.assertIn(phrase, flowing_setup)

        readme = (repository / "README.md").read_text(encoding="utf-8")
        identity = readme.split("## Identitäts- und Berechtigungsmodell", 1)[1].split(
            "## Einrichtung", 1
        )[0]
        for phrase in (
            "**Der eigene Buzz-Key.**",
            "**Ein zweiter Key für Claude Code auf diesem Rechner.**",
            "Die Agenten im Bereich „Agents“ von Buzz Desktop sind etwas anderes.",
            "Mit diesem Plugin haben sie nichts zu tun",
        ):
            self.assertIn(phrase, identity)
        self.assertIn("Runbook für den Buzz-Owner", readme)
        for command in (
            "buzz-admin add-member",
            "buzz channels add-member",
            "buzz channels remove-member",
            "buzz-admin remove-member",
        ):
            self.assertIn(command, readme)

    def test_engineering_contract_includes_repo_baseline_and_readonly_db_rules(self):
        plugin = Path(__file__).resolve().parent.parent
        contract = (
            plugin / "skills" / "engineering-contract" / "SKILL.md"
        ).read_text(encoding="utf-8")
        for phrase in (
            "## Repository baseline and hygiene",
            "`AGENTS.md`",
            "`@AGENTS.md`",
            "`CLAUDE.local.md`",
            "permissions.deny",
            "git branch --show-current",
            "Semantic Versioning (`MAJOR.MINOR.PATCH`)",
            "SELECT`-only",
            "Behavioral instructions (including plan mode) do not replace technical data",
        ):
            self.assertIn(phrase, contract)

    def test_communication_skill_forbids_uncommitted_results_and_documents_guards(self):
        plugin = Path(__file__).resolve().parent.parent
        skill = (
            plugin / "skills" / "buzz-team-communication" / "SKILL.md"
        ).read_text(encoding="utf-8")
        for phrase in (
            "never publish an uncommitted local change as a `result`",
            "Live, bereits ausgerollt",
            "```mermaid",
            "Mod-97-valid",
            "within 30 seconds of its `start`",
        ):
            self.assertIn(phrase, skill)

    def test_reflect_targets_claude_local_md_for_personal_preferences(self):
        plugin = Path(__file__).resolve().parent.parent
        reflect = (
            plugin / "skills" / "reflect" / "SKILL.md"
        ).read_text(encoding="utf-8")
        self.assertIn("## Cross-project knowledge", reflect)
        self.assertIn("`CLAUDE.local.md`", reflect)
        self.assertIn("Never put credentials in `CLAUDE.local.md`", reflect)


class IdentityPermissions(HelperTestCase):
    @unittest.skipIf(os.name == "nt", "POSIX permission bits do not apply on Windows")
    def test_world_readable_identity_is_refused(self):
        (self.home / "identity.json").chmod(0o644)
        os.chdir(self.workspace)
        self.assertEqual(1, self.run_cli(["start", "u-1", "Beginne"]))
        self.assertEqual([], self.calls())

    def test_permission_check_is_skipped_on_windows(self):
        # Windows reports 0o666 for every file, so the POSIX check must not run
        # there or no colleague on Windows could ever publish.
        (self.home / "identity.json").chmod(0o644)
        os.chdir(self.workspace)
        original = project_buzz.is_windows
        project_buzz.is_windows = lambda: True
        self.addCleanup(setattr, project_buzz, "is_windows", original)
        try:
            self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        finally:
            project_buzz.is_windows = original
        self.assertEqual(1, len([c for c in self.calls() if c[:2] == ["messages", "send"]]))

    def test_install_writes_a_launcher_on_windows(self):
        original = project_buzz.is_windows
        project_buzz.is_windows = lambda: True
        self.addCleanup(setattr, project_buzz, "is_windows", original)
        try:
            self.assertEqual(0, self.run_cli(["install"]))
        finally:
            project_buzz.is_windows = original
        launcher = self.home / "bin" / "project-buzz.cmd"
        self.assertTrue(launcher.is_file())
        self.assertIn("python", launcher.read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt", "the launcher is exactly what Windows needs")
    def test_no_launcher_on_posix(self):
        self.assertEqual(0, self.run_cli(["install"]))
        self.assertFalse((self.home / "bin" / "project-buzz.cmd").exists())


class CorrectionPhase(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)
        self.superseded = "a" * 64
        self.reply_event = "b" * 64
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": self.superseded,
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:orig-1]: #\n\nStart",
                    "tags": [],
                    "created_at": 1000,
                },
                {
                    "id": self.reply_event,
                    "content": "[AGENT-RESULT:claude.stratos:orig-1]: #\n\nErgebnis",
                    "tags": [["e", self.superseded, "", "reply"]],
                    "created_at": 1060,
                },
            ]
        )

    def test_correction_marker_is_top_level_with_superseded_reference(self):
        superseded = self.superseded
        self.assertEqual(
            0,
            self.run_cli(
                [
                    "correct",
                    "corr-1",
                    "Zeitangabe war falsch, Ergebnis bleibt.",
                    "--supersedes",
                    superseded,
                ]
            ),
        )
        send = [c for c in self.calls() if c[:2] == ["messages", "send"]][0]
        self.assertNotIn("--reply-to", send)
        content = self.sent_content()
        self.assertTrue(
            content.startswith("[AGENT-ACTIVITY:correction:claude.stratos:corr-1]: #\n\n")
        )
        # The reference is its own paragraph and links the superseded event;
        # the full ID survives in the URL.
        self.assertTrue(
            content.endswith(
                "Ergebnis bleibt.\n\nKorrigiertes Event: [aaaaaaaa]"
                "(buzz://message?channel=11111111-1111-1111-1111-111111111111"
                "&id={0})\n\n[AGENT-VER:{1}]: #".format(
                    superseded, project_buzz.HELPER_VERSION
                )
            )
        )

    def test_correction_requires_a_valid_superseded_event(self):
        self.assertEqual(
            1,
            self.run_cli(
                [
                    "correct",
                    "corr-2",
                    "Text",
                    "--supersedes",
                    "not-an-event",
                ]
            ),
        )
        self.assertEqual([], self.calls())

    def test_correction_rejects_unknown_superseded_event(self):
        missing = "9" * 64
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status = self.run_cli(
                [
                    "correct",
                    "corr-missing",
                    "Korrektur auf unbekanntes Event.",
                    "--supersedes",
                    missing,
                ]
            )
        self.assertEqual(1, status)
        self.assertIn("was not found in this channel", err.getvalue())
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "send"]])

    def test_correction_accepts_reply_event_id(self):
        status = self.run_cli(
            [
                "correct",
                "corr-reply",
                "Ergebnis im Thread korrigiert.",
                "--supersedes",
                self.reply_event,
            ]
        )
        self.assertEqual(0, status)
        self.assertIn(self.reply_event, self.sent_content())

    def test_correction_is_deduplicated(self):
        superseded = self.superseded
        arguments = ["correct", "corr-3", "Text", "--supersedes", superseded]
        self.assertEqual(0, self.run_cli(arguments))
        self.assertEqual(0, self.run_cli(arguments))
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertEqual(1, len(sends))

    def test_correction_has_no_channel_flag(self):
        with self.assertRaises(SystemExit):
            self.run_cli(
                ["correct", "corr-5", "Text", "--supersedes", self.superseded, "--im-kanal"]
            )
        self.assertEqual([], self.calls())

    def test_missing_supersedes_is_rejected_before_publish(self):
        with self.assertRaises(SystemExit):
            self.run_cli(["correct", "corr-4", "Text"])
        self.assertEqual([], self.calls())


class StandaloneDone(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)

    def test_done_posts_closed_top_level_result_without_broadcast(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            status = self.run_cli(
                ["done", "done-1", "**Analyse:** Kein Handlungsbedarf bei PR 42."]
            )
        self.assertEqual(0, status)
        send = [c for c in self.calls() if c[:2] == ["messages", "send"]][0]
        self.assertNotIn("--reply-to", send)
        self.assertNotIn("--broadcast", send)
        content = self.sent_content()
        self.assertTrue(
            content.startswith("[AGENT-RESULT:claude.stratos:done-1]: #\n\n")
        )
        payload = json.loads(stdout.getvalue())
        self.assertEqual("result", payload["phase"])

    def test_done_is_deduplicated_and_separate_from_threaded_result(self):
        self.assertEqual(0, self.run_cli(["done", "same-id", "Einzelpost fertig."]))
        self.assertEqual(0, self.run_cli(["done", "same-id", "Einzelpost fertig."]))
        self.assertEqual(
            0,
            self.run_cli(["result", "same-id", "b" * 64, "Thread-Ergebnis."]),
        )
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertEqual(2, len(sends))

    def test_done_has_no_broadcast_flag(self):
        with self.assertRaises(SystemExit):
            self.run_cli(["done", "done-2", "Text", "--im-kanal"])
        self.assertEqual([], self.calls())

    def test_done_is_closed_in_open_view(self):
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": "e" * 64,
                    "content": "[AGENT-RESULT:claude.stratos:done-1]: #\n\nFertig.",
                    "tags": [],
                    "created_at": int(time.time()) - 60,
                }
            ]
        )
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(0, self.run_cli(["open"]))
        report = json.loads(stdout.getvalue())
        self.assertEqual([], report["open"])
        self.assertEqual({"active": 0, "stale": 0, "blocked": 0}, report["counts"])


class StartLengthGuard(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)

    def test_start_over_80_words_is_rejected(self):
        long_start = "**Titel**\n\n" + " ".join("wort" for _ in range(85)) + "."
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status = self.run_cli(["start", "long-start-1", long_start])
        self.assertEqual(1, status)
        self.assertIn("buzz-start", err.getvalue())
        self.assertEqual([], self.calls())

    def test_start_over_80_words_allowed_with_komm_lang(self):
        long_start = "**Titel**\n\n" + " ".join("wort" for _ in range(85)) + "."
        os.environ["KOMM_LANG"] = "Begründung für den Test"
        self.addCleanup(os.environ.pop, "KOMM_LANG", None)
        self.assertEqual(0, self.run_cli(["start", "long-start-2", long_start]))
        self.assertEqual(1, len([c for c in self.calls() if c[:2] == ["messages", "send"]]))

    def test_start_between_41_and_80_words_warns_only(self):
        medium_start = "**Titel**\n\n" + " ".join("wort" for _ in range(50)) + "."
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status = self.run_cli(["start", "med-start-1", medium_start])
        self.assertEqual(0, status)
        self.assertIn("komm-check Hinweis", err.getvalue())
        self.assertIn("buzz-start", err.getvalue())


class OwnerMode(HelperTestCase):
    """--owner: the maintainer's pilot passes identity and channel per call."""

    CHANNEL = "33333333-3333-3333-3333-333333333333"

    def setUp(self):
        super().setUp()
        # No config and no identity: owner mode must not need either.
        os.environ["BUZZ_AGENT_HOME"] = str(self.root / "empty-home")
        self.locks = self.root / "pilot-state" / "protocol-publishes"
        self.env_log = self.root / "env.jsonl"
        self.owner_env = {
            "BUZZ_COMMS_OWNER_AGENT": "codex",
            "BUZZ_COMMS_OWNER_REPO": "alpha",
            "BUZZ_COMMS_OWNER_CHANNEL": self.CHANNEL,
            "BUZZ_COMMS_OWNER_LOCKS": str(self.locks),
            "BUZZ_COMMS_OWNER_BUZZ_BIN": str(self.fake_buzz),
            "BUZZ_RELAY_URL": "https://owner-relay.example",
            "BUZZ_PRIVATE_KEY": "owner-private",
            "BUZZ_AUTH_TAG": '["auth","owner"]',
            "BUZZ_COMMS_OWNER_NAMES": "Fleet Agent\nFirstMate\n",
            "FAKE_BUZZ_ENV_LOG": str(self.env_log),
        }
        for name, value in self.owner_env.items():
            os.environ[name] = value
            self.addCleanup(os.environ.pop, name, None)

    def owner(self, argv):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            status = self.run_cli(["--owner"] + argv)
        return status, stdout.getvalue()

    def test_owner_call_posts_a_bare_seat_with_the_given_identity(self):
        status, out = self.owner(["start", "u-1", "Beginne die Prüfung"])
        self.assertEqual(0, status)
        send = [c for c in self.calls() if c[:2] == ["messages", "send"]][0]
        self.assertEqual(self.CHANNEL, send[send.index("--channel") + 1])
        self.assertTrue(
            self.sent_content().startswith("[AGENT-ACTIVITY:started:codex:u-1]: #\n\n")
        )
        environment = json.loads(self.env_log.read_text().splitlines()[0])
        self.assertEqual("owner-private", environment["BUZZ_PRIVATE_KEY"])
        self.assertEqual('["auth","owner"]', environment["BUZZ_AUTH_TAG"])
        self.assertEqual("https://owner-relay.example", environment["BUZZ_RELAY_URL"])
        payload = json.loads(out)
        self.assertEqual(
            ["accepted", "event_id", "repo_id", "agent", "phase", "channel_id", "buzz_url"],
            list(payload),
        )
        self.assertEqual(("alpha", "codex", "start"),
                         (payload["repo_id"], payload["agent"], payload["phase"]))
        receipt = self.locks / "project-alpha-codex-start-u-1.lock" / "output.json"
        self.assertEqual(payload, json.loads(receipt.read_text()))

    def test_a_receipt_the_pilot_stored_still_deduplicates(self):
        lock = self.locks / "project-alpha-codex-result-u-2.lock"
        lock.mkdir(parents=True)
        stored = {"event_id": "e" * 64, "accepted": True, "duplicate": False,
                  "repo_id": "alpha", "agent": "codex", "phase": "result"}
        (lock / "output.json").write_text(json.dumps(stored) + "\n")
        status, out = self.owner(["result", "u-2", "a" * 64, "Anderer Text"])
        self.assertEqual(0, status)
        self.assertEqual([], self.calls())
        self.assertEqual(dict(stored, duplicate=True), json.loads(out))

    def test_variables_without_the_flag_change_nothing(self):
        os.environ["BUZZ_AGENT_HOME"] = str(self.home)
        os.chdir(self.workspace)
        self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        send = [c for c in self.calls() if c[:2] == ["messages", "send"]][0]
        self.assertEqual("11111111-1111-1111-1111-111111111111",
                         send[send.index("--channel") + 1])
        self.assertIn("claude.stratos", self.sent_content())
        self.assertFalse(self.locks.exists())

    def test_every_variable_is_required(self):
        for name in project_buzz.OWNER_VARIABLES + ("BUZZ_COMMS_OWNER_AGENT",):
            with self.subTest(missing=name):
                os.environ.pop(name)
                try:
                    self.assertEqual(1, self.owner(["start", "u-1", "Beginne"])[0])
                finally:
                    os.environ[name] = self.owner_env[name]
        self.assertEqual([], self.calls())

    def test_names_come_from_the_pilot_never_from_the_relay(self):
        self.assertEqual(1, self.owner(["start", "u-1", "@Fleet Agent mach das"])[0])
        self.assertEqual([], self.calls())
        self.assertEqual(0, self.owner(["start", "u-2", "Post an team@example.org"])[0])
        self.assertEqual([["messages", "send"]], [c[:2] for c in self.calls()])
        os.environ["BUZZ_COMMS_OWNER_NAMES"] = ""
        self.assertEqual(1, self.owner(["start", "u-3", "Post an team@example.org"])[0])
        self.assertEqual(1, len(self.calls()))

    def test_another_repo_or_command_is_refused(self):
        self.assertEqual(1, self.owner(["start", "u-1", "Beginne", "beta"])[0])
        self.assertEqual(1, self.owner(["doctor"])[0])
        self.assertEqual(1, self.owner(["attach", "u-a", "Text", "/tmp/x.png"])[0])
        os.environ["BUZZ_COMMS_OWNER_AGENT"] = "Codex Agent"
        self.assertEqual(1, self.owner(["start", "u-1", "Beginne"])[0])
        self.assertEqual([], self.calls())

    def test_owner_routine_groups_findings_and_deduplicates(self):
        status1, out1 = self.owner(["routine", "2026-11-29", "a" * 16, "Neuer Befund."])
        status2, out2 = self.owner(["routine", "2026-11-29", "a" * 16, "Neuer Befund."])
        self.assertEqual(0, status1)
        self.assertEqual(0, status2)
        self.assertTrue(json.loads(out2).get("duplicate"))
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertEqual(2, len(sends))
        self.assertNotIn("--reply-to", sends[0])
        self.assertIn("--reply-to", sends[1])
        self.assertTrue((self.locks.parent / "routines").is_dir())
        self.assertFalse((self.root / "empty-home").exists())

    def test_owner_done_and_notice_work(self):
        status1, out1 = self.owner(["done", "done-o1", "Kurzer Fund ohne Start."])
        self.assertEqual(0, status1)
        self.assertEqual("result", json.loads(out1)["phase"])
        status2, _ = self.owner(["notice", "not-o1", "b" * 64, "Hinweis auf Ergebnis."])
        self.assertEqual(0, status2)
        sends = [c for c in self.calls() if c[:2] == ["messages", "send"]]
        self.assertEqual(2, len(sends))
        self.assertNotIn("--reply-to", sends[0])
        self.assertNotIn("--broadcast", sends[0])
        self.assertNotIn("--broadcast", sends[1])

    def test_reads_need_no_seat(self):
        os.environ.pop("BUZZ_COMMS_OWNER_AGENT")
        self.assertEqual(0, self.owner(["open", "50"])[0])
        self.assertEqual(1, self.owner(["start", "u-1", "Beginne"])[0])
        self.assertEqual([["messages", "get"]], [c[:2] for c in self.calls()])

    def test_context_all_passes_the_raw_read_through(self):
        events = [{"id": "m1", "pubkey": "p" * 64, "created_at": 5,
                   "content": "[FABRIK-AUFTRAG:scout:x] Auftrag", "tags": [["h", "x"]]}]
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(events)
        status, out = self.owner(["context", "30", "--all"])
        self.assertEqual(0, status)
        self.assertEqual(events, json.loads(out))
        self.assertEqual(
            [["messages", "get", "--channel", self.CHANNEL, "--limit", "30"]], self.calls()
        )


class OpenView(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)
        # Fixture times are small offsets; shift them into the default window.
        self.base = int(time.time()) - 3600

    def messages(self, events):
        for event in events:
            event["created_at"] = self.base + event["created_at"]
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(events)

    def open_view(self, argv=("open",)):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(0, self.run_cli(list(argv)))
        return json.loads(stdout.getvalue())

    def test_open_lists_only_threads_without_a_closing_phase(self):
        self.messages(
            [
                {
                    "id": "r1",
                    "tags": [["e", "r1", "", "root"]],
                    "content": "[AGENT-ACTIVITY:started:codex.petra:petra-1-start] Beginnt",
                    "created_at": 100,
                },
                {
                    "id": "r1a",
                    "tags": [["e", "r1", "", "reply"]],
                    "content": "[AGENT-RESULT:codex.petra:petra-1] Abgeschlossen",
                    "created_at": 110,
                },
                {
                    "id": "r2",
                    "tags": [["e", "r2", "", "root"]],
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:open-1-start] Offen",
                    "created_at": 120,
                },
                {
                    "id": "r3",
                    "tags": [["e", "r3", "", "root"]],
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:block-1-start] Blocker",
                    "created_at": 130,
                },
                {
                    "id": "r3a",
                    "tags": [["e", "r3", "", "reply"]],
                    "content": "[AGENT-ACTIVITY:blocked:claude.stratos:block-1] Warte",
                    "created_at": 131,
                },
                {
                    "id": "r4",
                    "tags": [["e", "r4", "", "root"]],
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:corr-1-start] Wird korrigiert",
                    "created_at": 140,
                },
                {
                    "id": "r4a",
                    "tags": [["e", "r4", "", "reply"]],
                    "content": "[AGENT-ACTIVITY:correction:claude.stratos:corr-1] Korrektur",
                    "created_at": 141,
                },
                {
                    "id": "n1",
                    "tags": [["e", "n1", "", "root"]],
                    "content": "Normale Nachricht ohne Marker",
                    "created_at": 150,
                },
            ]
        )
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(0, self.run_cli(["open"]))
        payload = json.loads(stdout.getvalue())
        by_id = {entry["update_id"]: entry for entry in payload["open"]}
        self.assertEqual({"open-1-start", "block-1-start"}, set(by_id))
        self.assertEqual("active", by_id["open-1-start"]["state"])
        self.assertEqual("blocked", by_id["block-1-start"]["state"])
        self.assertEqual({"active": 1, "stale": 0, "blocked": 1}, payload["counts"])

    def test_open_reads_the_definition_shape(self):
        self.messages(
            [
                {
                    "id": "r1",
                    "tags": [["e", "r1", "", "root"]],
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:neu-1]: #\n\n**Neue Form**",
                    "created_at": 100,
                },
                {
                    "id": "r2",
                    "tags": [["e", "r2", "", "root"]],
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:neu-2]: #\n\nErledigt",
                    "created_at": 110,
                },
                {
                    "id": "r2a",
                    "tags": [["e", "r2", "", "reply"], ["broadcast", "1"]],
                    "content": "[AGENT-RESULT:claude.stratos:neu-2]: #\n\nFertig",
                    "created_at": 111,
                },
            ]
        )
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(0, self.run_cli(["open"]))
        payload = json.loads(stdout.getvalue())
        self.assertEqual(["neu-1"], [entry["update_id"] for entry in payload["open"]])
        self.assertEqual("**Neue Form**", payload["open"][0]["snippet"])

    def test_open_reads_the_last_week_by_default(self):
        os.environ["FAKE_BUZZ_MESSAGES"] = "[]"
        payload = self.open_view()
        call = [c for c in self.calls() if c[:2] == ["messages", "get"]][0]
        self.assertEqual("200", call[call.index("--limit") + 1])
        since = int(call[call.index("--since") + 1])
        self.assertAlmostEqual(time.time() - 168 * 3600, since, delta=60)
        self.assertEqual("codeapp", payload["repo_id"])
        self.assertEqual([], payload["open"])
        self.assertEqual(0, payload["reviewed"])
        self.assertEqual(168, payload["hours"])
        self.assertFalse(payload["truncated"])

    def test_an_old_open_start_is_found_behind_newer_traffic(self):
        # Three days old and still open: a fixed count of newest messages
        # pushed exactly this thread out of view.
        events = [{
            "id": "alt",
            "tags": [],
            "content": "[AGENT-ACTIVITY:started:claude.stratos:alt-1]: #\n\nNoch offen",
            "created_at": -3 * 86400,
        }]
        for index in range(6):
            root = "n{0}".format(index)
            events.append({"id": root, "tags": [], "created_at": index * 10,
                           "content": "[AGENT-ACTIVITY:started:rollout.bot:n-{0}]: #\n\nA".format(index)})
            events.append({"id": root + "r", "tags": [["e", root, "", "reply"]], "created_at": index * 10 + 1,
                           "content": "[AGENT-RESULT:rollout.bot:n-{0}]: #\n\nB".format(index)})
        self.messages(events)
        with mock.patch.object(project_buzz, "MESSAGES_PAGE", 3):
            payload = self.open_view()
        self.assertEqual(["alt-1"], [entry["update_id"] for entry in payload["open"]])
        self.assertEqual(13, payload["reviewed"])

    def test_a_limit_reads_the_newest_messages_once(self):
        os.environ["FAKE_BUZZ_MESSAGES"] = "[]"
        payload = self.open_view(["open", "codeapp", "50"])
        gets = [c for c in self.calls() if c[:2] == ["messages", "get"]]
        self.assertEqual(1, len(gets))
        self.assertNotIn("--since", gets[0])
        self.assertIsNone(payload["hours"])

    def test_limit_and_hours_together_are_rejected(self):
        self.assertEqual(1, self.run_cli(["open", "50", "--hours", "24"]))
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "get"]])

    def test_bare_number_is_read_as_a_limit(self):
        os.environ["FAKE_BUZZ_MESSAGES"] = "[]"
        self.assertEqual(0, self.run_cli(["open", "3"]))
        call = [c for c in self.calls() if c[:2] == ["messages", "get"]][0]
        self.assertEqual("3", call[call.index("--limit") + 1])

    def test_open_classifies_active_stale_blocked_and_resumed_threads(self):
        now = int(time.time())
        events = [
            {
                "id": "t_active",
                "tags": [],
                "content": "[AGENT-ACTIVITY:started:claude.stratos:a-1]: #\n[AGENT-LEASE:{0}]: #\n[AGENT-REF:mr:repo!1]: #\n\nAktiv".format(
                    now + 1800
                ),
                "created_at": now - 600,
            },
            {
                "id": "t_stale",
                "tags": [],
                "content": "[AGENT-ACTIVITY:started:claude.stratos:s-1]: #\n[AGENT-LEASE:{0}]: #\n\nVerwaist".format(
                    now - 60
                ),
                "created_at": now - 7200,
            },
            {
                "id": "t_default_stale",
                "tags": [],
                "content": "[AGENT-ACTIVITY:started:claude.stratos:ds-1]: #\n\nAlt ohne Lease",
                "created_at": now - 5 * 3600,
            },
            {
                "id": "t_resumed",
                "tags": [],
                "content": "[AGENT-ACTIVITY:started:claude.stratos:r-1]: #\n\nStart",
                "created_at": now - 3600,
            },
            {
                "id": "t_resumed_b",
                "tags": [["e", "t_resumed", "", "reply"]],
                "content": "[AGENT-ACTIVITY:blocked:claude.stratos:r-1-b]: #\n\nWarte",
                "created_at": now - 1800,
            },
            {
                "id": "t_resumed_p",
                "tags": [["e", "t_resumed", "", "reply"]],
                "content": "[AGENT-ACTIVITY:progress:claude.stratos:r-1-p]: #\n[AGENT-LEASE:{0}]: #\n\nWeiter".format(
                    now + 3600
                ),
                "created_at": now - 60,
            },
        ]
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(events)
        payload = self.open_view(["open", "50"])
        by_root = {entry["root"]: entry for entry in payload["open"]}
        self.assertEqual("active", by_root["t_active"]["state"])
        self.assertEqual("mr:repo!1", by_root["t_active"]["ref"])
        self.assertEqual("Aktiv", by_root["t_active"]["snippet"])
        self.assertEqual("stale", by_root["t_stale"]["state"])
        self.assertEqual("stale", by_root["t_default_stale"]["state"])
        self.assertEqual("active", by_root["t_resumed"]["state"])
        self.assertEqual(now + 3600, by_root["t_resumed"]["lease_until"])
        self.assertEqual({"active": 2, "stale": 2, "blocked": 0}, payload["counts"])


class LeasesAndRefs(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)

    def test_start_emits_invisible_lease_and_ref_definitions(self):
        os.environ["FAKE_BUZZ_MESSAGES"] = "[]"
        now = 1795900000
        stdout = io.StringIO()
        with mock.patch.object(project_buzz.time, "time", return_value=now):
            with contextlib.redirect_stdout(stdout):
                status = self.run_cli(
                    ["start", "u-lease", "Beginne Umbau", "--lease", "2h", "--ref", "mr:repo!42"]
                )
        self.assertEqual(0, status)
        sent = self.sent_content()
        self.assertEqual(
            "[AGENT-ACTIVITY:started:claude.stratos:u-lease]: #\n"
            "[AGENT-LEASE:1795907200]: #\n"
            "[AGENT-REF:mr:repo!42]: #\n\n"
            "Beginne Umbau\n\n"
            "[AGENT-VER:{0}]: #".format(project_buzz.HELPER_VERSION),
            sent,
        )
        receipt = json.loads(stdout.getvalue())
        self.assertEqual(1795907200, receipt["lease_until"])
        self.assertEqual("mr:repo!42", receipt["ref"])

    def test_invalid_lease_and_ref_are_rejected(self):
        for bad_lease in ("1m", "10d", "0h", "bald"):
            with self.subTest(lease=bad_lease):
                self.assertEqual(
                    1, self.run_cli(["start", "u-bad", "Text", "--lease", bad_lease])
                )
        for bad_ref in ("mit leerzeichen", "[bracket]", ""):
            with self.subTest(ref=bad_ref):
                self.assertEqual(
                    1, self.run_cli(["start", "u-bad-ref", "Text", "--ref", bad_ref])
                )
        self.assertEqual([], self.calls())

    def test_active_ref_blocks_duplicate_start_until_forced_or_stale(self):
        now = int(time.time())
        root = "b" * 64
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": root,
                    "tags": [],
                    "content": "[AGENT-ACTIVITY:started:claude.tim:tim-1]: #\n"
                    "[AGENT-LEASE:{0}]: #\n"
                    "[AGENT-REF:mr:repo!42]: #\n\nArbeitet dran".format(now + 1800),
                    "created_at": now - 120,
                }
            ]
        )
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            status = self.run_cli(
                ["start", "u-dup", "Zweiter Start", "--ref", "mr:repo!42"]
            )
        self.assertEqual(5, status)
        self.assertIn("mr:repo!42", stderr.getvalue())
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "send"]])

        # --force overrides an active conflict intentionally (and the failed
        # attempt above must not have left a wedged lock for the same ID).
        self.assertEqual(
            0,
            self.run_cli(
                ["start", "u-dup", "Übernehme bewusst", "--ref", "mr:repo!42", "--force"]
            ),
        )
        self.assertEqual(1, len([c for c in self.calls() if c[:2] == ["messages", "send"]]))

        # Once the earlier thread's lease is expired (stale), takeover needs no --force.
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": root,
                    "tags": [],
                    "content": "[AGENT-ACTIVITY:started:claude.tim:tim-1]: #\n"
                    "[AGENT-LEASE:{0}]: #\n"
                    "[AGENT-REF:mr:repo!99]: #\n\nVerwaist".format(now - 60),
                    "created_at": now - 7200,
                }
            ]
        )
        self.assertEqual(
            0, self.run_cli(["start", "u-takeover", "Übernehme verwaist", "--ref", "mr:repo!99"])
        )


class PostCloseGuard(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)
        self.root_id = "f" * 64
        self.result_id = "e" * 64

    def test_reply_to_closed_thread_is_refused_with_exit_5(self):
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": self.root_id,
                    "tags": [],
                    "content": "[AGENT-ACTIVITY:started:claude.tim:t-1]: #\n\nStart",
                    "created_at": 100,
                },
                {
                    "id": self.result_id,
                    "tags": [["e", self.root_id, "", "reply"]],
                    "content": "[AGENT-RESULT:claude.tim:t-1]: #\n\nGemergt.",
                    "created_at": 200,
                },
            ]
        )
        for phase in ("progress", "blocked", "result"):
            with self.subTest(phase=phase):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    status = self.run_cli(
                        [phase, "late-" + phase, self.root_id, "Veraltete Rückfrage"]
                    )
                self.assertEqual(5, status)
                self.assertIn("already closed", stderr.getvalue())
                self.assertIn(self.result_id, stderr.getvalue())
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "send"]])

    def test_reply_after_blocked_is_allowed(self):
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": self.root_id,
                    "tags": [],
                    "content": "[AGENT-ACTIVITY:started:claude.tim:t-2]: #\n\nStart",
                    "created_at": 100,
                },
                {
                    "id": "d" * 64,
                    "tags": [["e", self.root_id, "", "reply"]],
                    "content": "[AGENT-ACTIVITY:blocked:claude.tim:t-2-b]: #\n\nWarte auf Freigabe",
                    "created_at": 200,
                },
            ]
        )
        self.assertEqual(
            0,
            self.run_cli(
                ["progress", "t-2-p", self.root_id, "Freigabe liegt vor", "--lease", "1h"]
            ),
        )
        self.assertEqual(
            0, self.run_cli(["result", "t-2-r", self.root_id, "Abgeschlossen"])
        )
        self.assertEqual(2, len([c for c in self.calls() if c[:2] == ["messages", "send"]]))


class SecretGuard(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)

    def test_each_secret_shape_is_rejected(self):
        samples = (
            "nsec1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq",
            "Der Schlüssel sk-proj-abcdefghijklmnopqrstuvwxyz ist geheim.",
            "Token: ghp_abcdefghijklmnopqrstuvwxyz0123456789",
            "Slack xoxb-9876543210-abcdefghijkl",
            "AKIAIOSFODNN7EXAMPLE",
            "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0",
            '{"api_key": "abcdefghijklmnopqrstuvwxyz"}',
            "private_key=0123456789abcdef0123456789abcdef",
        )
        for index, content in enumerate(samples):
            with self.subTest(content=content[:24]):
                self.assertEqual(
                    1,
                    self.run_cli(["start", "u-secret-{0}".format(index), content]),
                )
        self.assertEqual(
            [], [c for c in self.calls() if c[:2] == ["messages", "send"]]
        )

    def test_bare_event_ids_and_commit_hashes_pass(self):
        content = (
            "Commit a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6a7b8c9d0e1f2a3b4c5d6a7b8c9d0e1f2 "
            "und Thread 1111111111111111111111111111111111111111111111111111111111111111."
        )
        self.assertEqual(0, self.run_cli(["start", "u-hash", content]))
        self.assertIn(content, self.sent_content())

    def test_correction_reference_line_is_not_a_secret(self):
        content = "Korrigiertes Event: {0}".format("a" * 64)
        self.assertEqual(content, project_buzz.validate_content(content))


class CliTimeout(HelperTestCase):
    def test_hung_cli_times_out_and_releases_the_lock(self):
        os.environ["BUZZ_AGENT_CLI_TIMEOUT_SECONDS"] = "1"
        os.environ["FAKE_BUZZ_SLEEP"] = "5"
        os.chdir(self.workspace)
        self.assertEqual(1, self.run_cli(["start", "u-1", "Beginne"]))
        # A timeout must leave the publish lock free, so the same-ID retry can
        # publish instead of being reported as a duplicate.
        os.environ.pop("FAKE_BUZZ_SLEEP")
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(0, self.run_cli(["start", "u-1", "Beginne"]))
        payload = json.loads(stdout.getvalue())
        # A fresh publish carries no duplicate marker; dedup would have set one.
        self.assertNotIn("duplicate", payload)


# BIP-340 test vectors, verbatim from bitcoin/bips bip-0340/test-vectors.csv.
# Columns: secret key, public key, aux_rand, message, signature, valid.
# An empty secret key marks a verification-only vector.
BIP340_VECTORS = [
    (
        "0000000000000000000000000000000000000000000000000000000000000003",
        "F9308A019258C31049344F85F89D5229B531C845836F99B08601F113BCE036F9",
        "0000000000000000000000000000000000000000000000000000000000000000",
        "0000000000000000000000000000000000000000000000000000000000000000",
        "E907831F80848D1069A5371B402410364BDF1C5F8307B0084C55F1CE2DCA8215"
        "25F66A4A85EA8B71E482A74F382D2CE5EBEEE8FDB2172F477DF4900D310536C0",
        True,
    ),
    (
        "B7E151628AED2A6ABF7158809CF4F3C762E7160F38B4DA56A784D9045190CFEF",
        "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
        "0000000000000000000000000000000000000000000000000000000000000001",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "6896BD60EEAE296DB48A229FF71DFE071BDE413E6D43F917DC8DCF8C78DE3341"
        "8906D11AC976ABCCB20B091292BFF4EA897EFCB639EA871CFA95F6DE339E4B0A",
        True,
    ),
    (
        "C90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B14E5C9",
        "DD308AFEC5777E13121FA72B9CC1B7CC0139715309B086C960E18FD969774EB8",
        "C87AA53824B4D7AE2EB035A2B5BBBCCC080E76CDC6D1692C4B0B62D798E6D906",
        "7E2D58D8B3BCDF1ABADEC7829054F90DDA9805AAB56C77333024B9D0A508B75C",
        "5831AAEED7B44BB74E5EAB94BA9D4294C49BCF2A60728D8B4C200F50DD313C1B"
        "AB745879A5AD954A72C45A91C3A51D3C7ADEA98D82F8481E0E1E03674A6F3FB7",
        True,
    ),
    (
        # test fails if msg is reduced modulo p or n
        "0B432B2677937381AEF05BB02A66ECD012773062CF3FA2549E44F58ED2401710",
        "25D1DFF95105F5253C4022F628A996AD3A0D95FBF21D468A1B33F8C160D8F517",
        "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF",
        "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF",
        "7EB0509757E246F19449885651611CB965ECC1A187DD51B64FDA1EDC9637D5EC"
        "97582B9CB13DB3933705B32BA982AF5AF25FD78881EBB32771FC5922EFC66EA3",
        True,
    ),
    (
        "",
        "D69C3509BB99E412E68B0FE8544E72837DFA30746D8BE2AA65975F29D22DC7B9",
        "",
        "4DF3C3F68FCC83B27E9D42C90431A72499F17875C81A599B566C9889B9696703",
        "00000000000000000000003B78CE563F89A0ED9414F5AA28AD0D96D6795F9C63"
        "76AFB1548AF603B3EB45C9F8207DEE1060CB71C04E80F593060B07D28308D7F4",
        True,
    ),
    (
        # public key not on the curve
        "",
        "EEFDEA4CDB677750A420FEE807EACF21EB9898AE79B9768766E4FAA04A2D4A34",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "6CFF5C3BA86C69EA4B7376F31A9BCB4F74C1976089B2D9963DA2E5543E177769"
        "69E89B4C5564D00349106B8497785DD7D1D713A8AE82B32FA79D5F7FC407D39B",
        False,
    ),
    (
        # has_even_y(R) is false
        "",
        "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "FFF97BD5755EEEA420453A14355235D382F6472F8568A18B2F057A1460297556"
        "3CC27944640AC607CD107AE10923D9EF7A73C643E166BE5EBEAFA34B1AC553E2",
        False,
    ),
    (
        # negated message
        "",
        "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "1FA62E331EDBC21C394792D2AB1100A7B432B013DF3F6FF4F99FCB33E0E1515F"
        "28890B3EDB6E7189B630448B515CE4F8622A954CFE545735AAEA5134FCCDB2BD",
        False,
    ),
    (
        # negated s value
        "",
        "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "6CFF5C3BA86C69EA4B7376F31A9BCB4F74C1976089B2D9963DA2E5543E177769"
        "961764B3AA9B2FFCB6EF947B6887A226E8D7C93E00C5ED0C1834FF0D0C2E6DA6",
        False,
    ),
    (
        # sG - eP is infinite. Test fails in single verification if has_even
        # _y(inf) is defined as true and x(inf) as 0
        "",
        "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "0000000000000000000000000000000000000000000000000000000000000000"
        "123DDA8328AF9C23A94C1FEECFD123BA4FB73476F0D594DCB65C6425BD186051",
        False,
    ),
    (
        # sG - eP is infinite. Test fails in single verification if has_even
        # _y(inf) is defined as true and x(inf) as 1
        "",
        "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "0000000000000000000000000000000000000000000000000000000000000001"
        "7615FBAF5AE28864013C099742DEADB4DBA87F11AC6754F93780D5A1837CF197",
        False,
    ),
    (
        # sig[0:32] is not an X coordinate on the curve
        "",
        "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "4A298DACAE57395A15D0795DDBFD1DCB564DA82B0F269BC70A74F8220429BA1D"
        "69E89B4C5564D00349106B8497785DD7D1D713A8AE82B32FA79D5F7FC407D39B",
        False,
    ),
    (
        # sig[0:32] is equal to field size
        "",
        "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F"
        "69E89B4C5564D00349106B8497785DD7D1D713A8AE82B32FA79D5F7FC407D39B",
        False,
    ),
    (
        # sig[32:64] is equal to curve order
        "",
        "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "6CFF5C3BA86C69EA4B7376F31A9BCB4F74C1976089B2D9963DA2E5543E177769"
        "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141",
        False,
    ),
    (
        # public key is not a valid X coordinate because it exceeds the fiel
        # d size
        "",
        "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC30",
        "",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "6CFF5C3BA86C69EA4B7376F31A9BCB4F74C1976089B2D9963DA2E5543E177769"
        "69E89B4C5564D00349106B8497785DD7D1D713A8AE82B32FA79D5F7FC407D39B",
        False,
    ),
    (
        # message of size 0 (added 2022-12)
        "0340034003400340034003400340034003400340034003400340034003400340",
        "778CAA53B4393AC467774D09497A87224BF9FAB6F6E68B23086497324D6FD117",
        "0000000000000000000000000000000000000000000000000000000000000000",
        "",
        "71535DB165ECD9FBBC046E5FFAEA61186BB6AD436732FCCC25291A55895464CF"
        "6069CE26BF03466228F19A3A62DB8A649F2D560FAC652827D1AF0574E427AB63",
        True,
    ),
    (
        # message of size 1 (added 2022-12)
        "0340034003400340034003400340034003400340034003400340034003400340",
        "778CAA53B4393AC467774D09497A87224BF9FAB6F6E68B23086497324D6FD117",
        "0000000000000000000000000000000000000000000000000000000000000000",
        "11",
        "08A20A0AFEF64124649232E0693C583AB1B9934AE63B4C3511F3AE1134C6A303"
        "EA3173BFEA6683BD101FA5AA5DBC1996FE7CACFC5A577D33EC14564CEC2BACBF",
        True,
    ),
    (
        # message of size 17 (added 2022-12)
        "0340034003400340034003400340034003400340034003400340034003400340",
        "778CAA53B4393AC467774D09497A87224BF9FAB6F6E68B23086497324D6FD117",
        "0000000000000000000000000000000000000000000000000000000000000000",
        "0102030405060708090A0B0C0D0E0F1011",
        "5130F39A4059B43BC7CAC09A19ECE52B5D8699D1A71E3C52DA9AFDB6B50AC370"
        "C4A482B77BF960F8681540E25B6771ECE1E5A37FD80E5A51897C5566A97EA5A5",
        True,
    ),
    (
        # message of size 100 (added 2022-12)
        "0340034003400340034003400340034003400340034003400340034003400340",
        "778CAA53B4393AC467774D09497A87224BF9FAB6F6E68B23086497324D6FD117",
        "0000000000000000000000000000000000000000000000000000000000000000",
        "9999999999999999999999999999999999999999999999999999999999999999"
        "9999999999999999999999999999999999999999999999999999999999999999"
        "9999999999999999999999999999999999999999999999999999999999999999"
        "99999999",
        "403B12B0D8555A344175EA7EC746566303321E5DBFA8BE6F091635163ECA79A8"
        "585ED3E3170807E7C03B720FC54C7B23897FCBA0E9D0B4A06894CFD249F22367",
        True,
    ),
]


class Bip340Signing(unittest.TestCase):
    """The signing primitive against the official BIP-340 vectors.

    A wrong signature is rejected by the relay rather than accepted, so these
    vectors are the gate that keeps provision from producing dead identities.
    """

    def test_signing_matches_the_published_vectors(self):
        for secret, pubkey, aux, message, signature, _valid in BIP340_VECTORS:
            if not secret:
                continue
            with self.subTest(pubkey=pubkey):
                produced = project_buzz.schnorr_sign(
                    bytes.fromhex(message),
                    int(secret, 16),
                    bytes.fromhex(aux),
                )
                self.assertEqual(signature.lower(), produced.hex())

    def test_public_key_derivation_matches_the_published_vectors(self):
        for secret, pubkey, _aux, _message, _signature, _valid in BIP340_VECTORS:
            if not secret:
                continue
            with self.subTest(pubkey=pubkey):
                derived = project_buzz.x_only_public_key(int(secret, 16))
                self.assertEqual(pubkey.lower(), derived.hex())

    def test_verification_matches_the_published_vectors(self):
        for _secret, pubkey, _aux, message, signature, valid in BIP340_VECTORS:
            with self.subTest(pubkey=pubkey, signature=signature[:16]):
                self.assertEqual(
                    valid,
                    project_buzz.schnorr_verify(
                        bytes.fromhex(message),
                        bytes.fromhex(pubkey),
                        bytes.fromhex(signature),
                    ),
                )


class KeyGeneration(unittest.TestCase):
    def test_generated_keys_are_lowercase_hex_of_the_right_length(self):
        secret, public = project_buzz.generate_keypair()
        self.assertRegex(secret, r"\A[0-9a-f]{64}\Z")
        self.assertRegex(public, r"\A[0-9a-f]{64}\Z")

    def test_each_call_produces_a_fresh_key(self):
        first, _ = project_buzz.generate_keypair()
        second, _ = project_buzz.generate_keypair()
        self.assertNotEqual(first, second)

    def test_public_key_belongs_to_the_generated_secret(self):
        secret, public = project_buzz.generate_keypair()
        message = b"\x11" * 32
        signature = project_buzz.schnorr_sign(message, int(secret, 16))
        self.assertTrue(
            project_buzz.schnorr_verify(message, bytes.fromhex(public), signature)
        )


# Produced by the Rust reference (buzz-sdk example compute_auth_tag) so the
# Python side is checked against the implementation the relay verifies with.
# Throwaway key from the NIP-19 specification, never used on a relay.
RUST_OWNER_SECRET_HEX = (
    "67dea2ed018072d675f5415ecfaed7d2597555e202d85b3d65ea4e58d2d92ffa"
)
RUST_OWNER_SECRET_NSEC = (
    "nsec1vl029mgpspedva04g90vltkh6fvh240zqtv9k0t9af8935ke9laqsnlfe5"
)
RUST_OWNER_PUBLIC = "7e7e9c42a91bfef19fa929e5fda1b72e0ebc1a4c1141673e2794234d86addf4e"
RUST_AGENT_PUBLIC = "f9308a019258c31049344f85f89d5229b531c845836f99b08601f113bce036f9"
RUST_AUTH_TAG = (
    '["auth","7e7e9c42a91bfef19fa929e5fda1b72e0ebc1a4c1141673e2794234d86addf4e",'
    '"","d1c99dfdda91bc91833bd9b7b64654916f1bd65c21b2fdc2e2baef13a9f32701'
    '19753a514078e5d564313649720b13a8e9fa910b308a708000d60aa1d9d0db09"]'
)


class OwnerSecretParsing(unittest.TestCase):
    def test_hex_and_nsec_resolve_to_the_same_key(self):
        self.assertEqual(
            project_buzz.parse_owner_secret(RUST_OWNER_SECRET_HEX),
            project_buzz.parse_owner_secret(RUST_OWNER_SECRET_NSEC),
        )

    def test_owner_public_key_matches_the_rust_reference(self):
        secret = project_buzz.parse_owner_secret(RUST_OWNER_SECRET_NSEC)
        self.assertEqual(
            RUST_OWNER_PUBLIC, project_buzz.x_only_public_key(secret).hex()
        )

    def test_surrounding_whitespace_is_tolerated(self):
        self.assertEqual(
            project_buzz.parse_owner_secret(RUST_OWNER_SECRET_HEX),
            project_buzz.parse_owner_secret("  " + RUST_OWNER_SECRET_HEX + "\n"),
        )

    def test_garbage_is_an_operator_error_without_echoing_the_input(self):
        with self.assertRaises(project_buzz.UserError) as caught:
            project_buzz.parse_owner_secret("not-a-key-at-all")
        self.assertNotIn("not-a-key-at-all", str(caught.exception))

    def test_npub_is_rejected_as_the_wrong_key_kind(self):
        with self.assertRaises(project_buzz.UserError):
            project_buzz.parse_owner_secret(
                "npub180cvv07tjdrrgpa0j7j7tmnyl2yr6yr7l8j4s3evf6u64th6gkwsyjh6w6"
            )


class AuthTagComposition(unittest.TestCase):
    def test_rust_produced_tag_verifies(self):
        self.assertEqual(
            RUST_OWNER_PUBLIC,
            project_buzz.verify_auth_tag(RUST_AUTH_TAG, RUST_AGENT_PUBLIC),
        )

    def test_python_produced_tag_has_the_wire_shape_and_verifies(self):
        secret = project_buzz.parse_owner_secret(RUST_OWNER_SECRET_HEX)
        tag = project_buzz.compute_auth_tag(secret, RUST_AGENT_PUBLIC)
        parsed = json.loads(tag)
        self.assertEqual("auth", parsed[0])
        self.assertEqual(RUST_OWNER_PUBLIC, parsed[1])
        self.assertEqual("", parsed[2])
        self.assertRegex(parsed[3], r"\A[0-9a-f]{128}\Z")
        self.assertEqual(
            RUST_OWNER_PUBLIC, project_buzz.verify_auth_tag(tag, RUST_AGENT_PUBLIC)
        )

    def test_tag_for_one_agent_does_not_verify_for_another(self):
        secret = project_buzz.parse_owner_secret(RUST_OWNER_SECRET_HEX)
        tag = project_buzz.compute_auth_tag(secret, RUST_AGENT_PUBLIC)
        _, other_agent = project_buzz.generate_keypair()
        self.assertIsNone(project_buzz.verify_auth_tag(tag, other_agent))

    def test_self_attestation_is_rejected(self):
        secret = project_buzz.parse_owner_secret(RUST_OWNER_SECRET_HEX)
        with self.assertRaises(project_buzz.UserError):
            project_buzz.compute_auth_tag(secret, RUST_OWNER_PUBLIC)


class ProvisionWithoutBinaries(HelperTestCase):
    def setUp(self):
        super().setUp()
        os.environ["BUZZ_OWNER_PRIVATE_KEY"] = RUST_OWNER_SECRET_HEX
        self.addCleanup(os.environ.pop, "BUZZ_OWNER_PRIVATE_KEY", None)
        (self.home / "identity.json").unlink()

    def provision(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = self.run_cli(
                ["provision", "--display-name", "Georg (Claude Code)", "--about", "Mac"]
            )
        return code, stdout.getvalue()

    def test_provision_writes_a_verifiable_identity(self):
        code, _ = self.provision()
        self.assertEqual(0, code)
        identity = json.loads((self.home / "identity.json").read_text())
        self.assertEqual(
            RUST_OWNER_PUBLIC,
            project_buzz.verify_auth_tag(
                identity["auth_tag"], identity["public_key"]
            ),
        )
        self.assertEqual(
            identity["public_key"],
            project_buzz.x_only_public_key(int(identity["private_key"], 16)).hex(),
        )

    def test_provision_calls_only_the_buzz_cli(self):
        self.assertEqual(0, self.provision()[0])
        commands = [call[:2] for call in self.calls()]
        self.assertEqual([["users", "set-profile"]], commands)

    def test_provision_does_not_print_private_key_material(self):
        _, output = self.provision()
        identity = json.loads((self.home / "identity.json").read_text())
        self.assertNotIn(identity["private_key"], output)
        self.assertNotIn(RUST_OWNER_SECRET_HEX, output)
        self.assertIn(identity["public_key"], output)

    def test_existing_identity_is_not_replaced_without_force(self):
        self.assertEqual(0, self.provision()[0])
        first = (self.home / "identity.json").read_text()
        code, output = self.provision()
        self.assertEqual(0, code)
        self.assertEqual(first, (self.home / "identity.json").read_text())
        self.assertTrue(json.loads(output)["reused_identity"])

    def test_existing_identity_republishes_its_profile_without_owner_key(self):
        # The repair path for an identity whose profile never reached the relay:
        # same key, profile published again, no owner key asked for.
        self.assertEqual(0, self.provision()[0])
        identity = json.loads((self.home / "identity.json").read_text())
        os.environ.pop("BUZZ_OWNER_PRIVATE_KEY")
        self.log.unlink()
        code, output = self.provision()
        self.assertEqual(0, code)
        self.assertEqual([["users", "set-profile"]], [c[:2] for c in self.calls()])
        self.assertEqual(identity["public_key"], json.loads(output)["public_key"])
        self.assertNotIn(identity["private_key"], output)


class DoctorProfileCheck(HelperTestCase):
    def doctor(self):
        os.chdir(self.workspace)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = self.run_cli(["doctor"])
        payload = json.loads(stdout.getvalue())
        return code, [check for check in payload["checks"] if check[0] == "profile"]

    def test_missing_profile_fails_and_names_the_repair(self):
        os.environ["FAKE_BUZZ_NO_PROFILE"] = "1"
        code, profile = self.doctor()
        self.assertEqual(1, code)
        self.assertEqual("fail", profile[0][1])
        self.assertIn("project-buzz provision", profile[0][2])

    def test_published_profile_passes(self):
        code, profile = self.doctor()
        self.assertEqual(0, code)
        self.assertEqual("ok", profile[0][1])


class ObsoleteBinaryConfig(HelperTestCase):
    def test_doctor_reports_obsolete_binary_keys_without_failing(self):
        config = json.loads((self.home / "config.json").read_text())
        config["buzz_admin_bin"] = "/nowhere/buzz-admin"
        config["auth_tag_bin"] = "/nowhere/compute_auth_tag"
        (self.home / "config.json").write_text(json.dumps(config), encoding="utf-8")
        os.chdir(self.workspace)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = self.run_cli(["doctor"])
        payload = json.loads(stdout.getvalue())
        self.assertEqual(0, code)
        self.assertTrue(payload["ok"])
        obsolete = [check for check in payload["checks"] if check[0] == "obsolete_keys"]
        self.assertEqual(1, len(obsolete))
        self.assertEqual("warn", obsolete[0][1])


class AgentVersionTracking(HelperTestCase):
    def test_versions_command_summarizes_agents_and_latest_semver(self):
        os.chdir(self.workspace)
        now = 1796000000
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": "1" * 64,
                    "tags": [],
                    "created_at": now - 300,
                    "content": "[AGENT-RESULT:claude.alex:u-1]: #\n\nAlt ohne Version",
                },
                {
                    "id": "2" * 64,
                    "tags": [],
                    "created_at": now - 200,
                    "content": "[AGENT-RESULT:claude.pat:u-2]: #\n\nNeu\n\n[AGENT-VER:0.9.0]: #",
                },
                {
                    "id": "3" * 64,
                    "tags": [],
                    "created_at": now - 100,
                    "content": "[AGENT-ACTIVITY:started:claude.pat:u-3]: #\n\nAktuell\n\n[AGENT-VER:0.10.0]: #",
                },
            ]
        )
        stdout = io.StringIO()
        with mock.patch.object(project_buzz.time, "time", return_value=now):
            with contextlib.redirect_stdout(stdout):
                code = self.run_cli(["versions"])
        self.assertEqual(0, code)
        payload = json.loads(stdout.getvalue())
        self.assertEqual("0.10.0", payload["latest_seen_version"])
        self.assertEqual(2, len(payload["agents"]))
        self.assertEqual("claude.pat", payload["agents"][0]["agent"])
        self.assertEqual("0.10.0", payload["agents"][0]["helper_version"])
        self.assertEqual("claude.alex", payload["agents"][1]["agent"])
        self.assertIsNone(payload["agents"][1]["helper_version"])

    def test_open_reports_latest_seen_version_and_strips_version_line_from_snippet(self):
        os.chdir(self.workspace)
        now = 1796000000
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": "a" * 64,
                    "tags": [],
                    "created_at": now - 60,
                    "content": "[AGENT-ACTIVITY:started:claude.alex:u-open]: #\n\nArbeite dran\n\n[AGENT-VER:0.39.0]: #",
                }
            ]
        )
        stdout = io.StringIO()
        with mock.patch.object(project_buzz.time, "time", return_value=now):
            with contextlib.redirect_stdout(stdout):
                code = self.run_cli(["open"])
        self.assertEqual(0, code)
        payload = json.loads(stdout.getvalue())
        self.assertEqual("0.39.0", payload["latest_seen_version"])
        self.assertEqual(1, len(payload["open"]))
        self.assertEqual("Arbeite dran", payload["open"][0]["snippet"])

    def test_owner_mode_supports_versions_read(self):
        now = 1796000000
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": "b" * 64,
                    "tags": [],
                    "created_at": now - 60,
                    "content": "[AGENT-RESULT:agy:u-owner]: #\n\nFertig\n\n[AGENT-VER:0.39.0]: #",
                }
            ]
        )
        owner_env = {
            "BUZZ_COMMS_OWNER_REPO": "codeapp",
            "BUZZ_COMMS_OWNER_CHANNEL": "11111111-1111-1111-1111-111111111111",
            "BUZZ_COMMS_OWNER_LOCKS": str(self.root / "locks"),
            "BUZZ_COMMS_OWNER_BUZZ_BIN": str(self.fake_buzz),
            "BUZZ_RELAY_URL": "https://relay.example.invalid",
            "BUZZ_PRIVATE_KEY": "1" * 64,
            "BUZZ_AUTH_TAG": "2" * 64,
        }
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, owner_env, clear=False):
            with mock.patch.object(project_buzz.time, "time", return_value=now):
                with contextlib.redirect_stdout(stdout):
                    code = self.run_cli(["--owner", "versions"])
        self.assertEqual(0, code)
        payload = json.loads(stdout.getvalue())
        self.assertEqual("0.39.0", payload["latest_seen_version"])
        self.assertEqual("agy", payload["agents"][0]["agent"])


class ChannelQualityGuards(HelperTestCase):
    """Deterministic guards for Mermaid, IBANs, Review-ready, open threads and quick pairs."""

    def setUp(self):
        super().setUp()
        os.chdir(self.workspace)

    def test_mermaid_fence_is_rejected_for_buzz_even_with_komm_lang(self):
        content = "Ablauf:\n\n```mermaid\ngraph TD\n  A --> B\n```\n"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = self.run_cli(["done", "u-mermaid-1", content])
        self.assertEqual(1, code)
        self.assertIn("Mermaid", stderr.getvalue())
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "send"]])

        os.environ["KOMM_LANG"] = "Begründung"
        try:
            code2 = self.run_cli(["done", "u-mermaid-2", content])
        finally:
            del os.environ["KOMM_LANG"]
        self.assertEqual(1, code2)
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "send"]])

    def test_mermaid_word_in_prose_and_jira_profile_still_pass(self):
        errors, _ = project_buzz.komm_check(
            "Statt `mermaid` nutzen wir eine gerenderte Skizze.", "buzz"
        )
        self.assertEqual([], errors)
        jira_errors, _ = project_buzz.komm_check(
            "```mermaid\ngraph TD\n  A --> B\n```", "jira"
        )
        self.assertEqual([], jira_errors)

    def test_valid_iban_is_rejected_as_secret_material(self):
        # Official ISO 13616 / bank documentation synthetic test IBANs.
        samples = (
            "Konto DE89 3704 0044 0532 0130 00 im Export gefunden.",
            "Betrag DE89 3704 0044 0532 0130 00 EUR offen.",
            "Kompakt DE89370400440532013000 ohne Leerzeichen.",
            "AT61 1904 3002 3457 3201 geprüft.",
            "CH93 0076 2011 6238 5295 7 geprüft.",
        )
        for index, content in enumerate(samples):
            with self.subTest(sample=content[:24]):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    code = self.run_cli(["done", "u-iban-{0}".format(index), content])
                self.assertEqual(1, code)
                self.assertIn("must not contain secret material", stderr.getvalue())
                self.assertIn("iban", stderr.getvalue())
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "send"]])

    def test_invalid_checksum_or_masked_iban_and_device_ids_pass(self):
        samples = (
            "Maskierte IBAN DE89 **** **** **** 00 geprüft.",
            "Ungültige Prüfziffer DE00 3704 0044 0532 0130 00.",
            "Zähler 1ESY99990001 und Box GTHE0300026833 geprüft.",
        )
        for index, content in enumerate(samples):
            with self.subTest(sample=content[:24]):
                self.assertEqual(
                    0, self.run_cli(["done", "u-iban-ok-{0}".format(index), content])
                )

    def test_review_ready_without_url_or_ref_is_rejected_on_result_and_done(self):
        for cmd in (
            ["result", "u-rr-1", "a" * 64, "Nicht live, Review-ready: alle Tests grün."],
            ["done", "u-rr-2", "Nicht live, **Review-ready**: Branch gepusht."],
        ):
            with self.subTest(cmd=cmd[0]):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    code = self.run_cli(cmd)
                self.assertEqual(1, code)
                self.assertIn("Review-ready requires the URL", stderr.getvalue())
        self.assertEqual([], [c for c in self.calls() if c[:2] == ["messages", "send"]])

    def test_review_ready_with_url_or_negated_passes_cleanly(self):
        samples = (
            "Nicht live, Review-ready: https://git.example.org/org/repo/-/merge_requests/42",
            "Noch nicht Review-ready, weil Tests fehlen.",
            "Der Zustand `Review-ready` braucht eine MR-URL.",
        )
        for index, content in enumerate(samples):
            with self.subTest(sample=content[:32]):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    code = self.run_cli(["done", "u-rr-ok-{0}".format(index), content])
                self.assertEqual(0, code)
                self.assertNotIn("Review-ready nennt", stderr.getvalue())

    def test_review_ready_with_shorthand_ref_warns_but_passes(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = self.run_cli(
                ["done", "u-rr-ref", "Nicht live, Review-ready: MR !42 wartet auf Abnahme."]
            )
        self.assertEqual(0, code)
        self.assertIn("keine URL", stderr.getvalue())

    def test_context_warns_when_current_agent_has_open_threads_only(self):
        now = 1796000000
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": "a" * 64,
                    "tags": [],
                    "created_at": now - 600,
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:own-1]: #\n\nEigener Thread",
                },
                {
                    "id": "b" * 64,
                    "tags": [],
                    "created_at": now - 500,
                    "content": "[AGENT-ACTIVITY:started:codex.petra:other-1]: #\n\nFremder Thread",
                },
            ]
        )
        stderr = io.StringIO()
        stdout = io.StringIO()
        with mock.patch.object(project_buzz.time, "time", return_value=now):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = self.run_cli(["context"])
        self.assertEqual(0, code)
        self.assertIn("claude.stratos still has 1 open thread(s)", stderr.getvalue())
        self.assertIn("aaaaaaaa", stderr.getvalue())
        self.assertNotIn("bbbbbbbb", stderr.getvalue())

    def test_start_with_ref_warns_when_current_agent_has_other_open_threads(self):
        now = 1796000000
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": "c" * 64,
                    "tags": [],
                    "created_at": now - 600,
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:old-1]: #\n\nAlter Thread",
                }
            ]
        )
        stderr = io.StringIO()
        with mock.patch.object(project_buzz.time, "time", return_value=now):
            with contextlib.redirect_stderr(stderr):
                code = self.run_cli(
                    ["start", "u-new", "**Neuer Start**\nKurztext.", "--ref", "mr:codeapp!99"]
                )
        self.assertEqual(0, code)
        self.assertIn("start: claude.stratos still has 1 open thread(s)", stderr.getvalue())

    def test_quick_result_within_30s_of_start_prints_done_hint(self):
        now = 1796000000
        root_id = "d" * 64
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": root_id,
                    "tags": [],
                    "created_at": now - 5,
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:fast-1]: #\n\nStart",
                }
            ]
        )
        stderr = io.StringIO()
        with mock.patch.object(project_buzz.time, "time", return_value=now):
            with contextlib.redirect_stderr(stderr):
                code = self.run_cli(["result", "u-fast-r", root_id, "Fertig."])
        self.assertEqual(0, code)
        self.assertIn("project-buzz done", stderr.getvalue())

        # Older start (> 30s) emits no hint.
        os.environ["FAKE_BUZZ_MESSAGES"] = json.dumps(
            [
                {
                    "id": root_id,
                    "tags": [],
                    "created_at": now - 120,
                    "content": "[AGENT-ACTIVITY:started:claude.stratos:slow-1]: #\n\nStart",
                }
            ]
        )
        stderr_slow = io.StringIO()
        with mock.patch.object(project_buzz.time, "time", return_value=now):
            with contextlib.redirect_stderr(stderr_slow):
                code_slow = self.run_cli(["result", "u-slow-r", root_id, "Fertig."])
        self.assertEqual(0, code_slow)
        self.assertNotIn("project-buzz done", stderr_slow.getvalue())


if __name__ == "__main__":
    unittest.main()
