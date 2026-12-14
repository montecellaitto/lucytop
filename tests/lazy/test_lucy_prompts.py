import copy
import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import lucytop.lazy.optimize as lazy_optimize
import lucytop.lazy.terminal as lazy
import lucytop.core.config as lucy_config
import lucytop.lucy.log_summary as lucy_log_summary

HASHES = {
    "agent": "8e6a94e19f5a7e391bf1e95f86f2ed26ed3e5603c2c5b50f7300dcfa4db0931f",
    "intent": "9ab59c152bcfc34a82510ee20daea60b5924b6f45b4fdfbbc843764b6d4aba66",
    "recipe": "fc28be510075d533536f836a4065e7e427ba6d0ddd3d6d0ba2a3a9679c53ca19",
    "sage": "3eb9c3e644ffe582d7f0d6a75d171aa035596c4c8ef5e1d85894ebded89f2807",
    "summary": "c1395254cd07fb385742178f83c8ebcb9082517b3ee2ae36c74e353bf394c68a",
}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


class PromptTests(unittest.TestCase):
    def test_prompts_unchanged(self):
        self.assertEqual(digest(lazy.PROMPT), HASHES["agent"])
        self.assertEqual(digest(lazy.INTENT), HASHES["intent"])
        self.assertEqual(digest(lazy_optimize.RECIPE), HASHES["recipe"])
        self.assertEqual(digest(lazy_optimize.SAGE), HASHES["sage"])
        self.assertEqual(digest(lucy_log_summary.PROMPT), HASHES["summary"])

    def test_prompt_keeps_literal_braces(self):
        self.assertIn('ASK {"question":', lazy.PROMPT)

    def test_prompt_substitution(self):
        self.assertEqual(lucy_config.prompt("lazy_intent"), lazy.INTENT)
        with self.assertRaises(KeyError):
            lucy_config.prompt("lazy_agent")

    def test_limits_drive_round_check(self):
        cfg = copy.deepcopy(lucy_config.config())
        cfg["limits"]["rounds"] = 1
        with tempfile.TemporaryDirectory() as temp, patch("lucytop.lazy.terminal.context", return_value={}), \
                patch.object(lucy_config, "config", return_value=cfg), \
                patch.object(lucy_config, "claude_cli", return_value=str(Path(temp)/"fake")):
            folder = Path(temp)
            cli = folder/"fake"
            cli.write_text("""#!/usr/bin/env python3
import json,sys
facts=json.load(sys.stdin)
if "results" not in facts:
    print("PLAN Verify")
    print("CHECK system")
else:
    print("FINDING Looked")
    print("CHECK memory")
""")
            cli.chmod(0o700)
            s = lazy.Session(folder)
            self.addCleanup(s.close)
            s.ask("what version is this Mac running?", force=True)
            with self.assertRaisesRegex(ValueError, "Diagnostic limit reached"):
                for _ in range(250):
                    s.review()
                    time.sleep(.01)
            self.assertEqual(s.rounds, 1)
