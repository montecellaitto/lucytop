import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"src"))


class SecretsTests(unittest.TestCase):
    def test_clean_masks_and_keeps(self):
        from lucytop.core.secrets import SECRET_RULES, clean
        self.assertTrue(SECRET_RULES)
        self.assertIn("[redacted]@", clean("postgres://u:pw@db:5432"))
        self.assertNotIn("ghp_", clean("GITHUB_TOKEN=ghp_abcdefgh12345678"))
        docker_id = "a" * 32 + "0123456789abcdef" * 2
        self.assertEqual(len(docker_id), 64)
        self.assertEqual(clean(docker_id), docker_id)
        import lucytop.lazy.terminal as lazy_terminal
        self.assertIs(lazy_terminal.clean, clean)
        self.assertIs(lazy_terminal.SECRET_RULES, SECRET_RULES)


if __name__ == "__main__":
    unittest.main()


def test_prose_password_masked_and_json_kept():
    import json
    from lucytop.plane.store import mask_text
    assert mask_text("my password is hunter2")[0] == "my password is [redacted]"
    assert mask_text("passwd hunter2")[0] == "passwd [redacted]"
    assert mask_text("password")[0] == "password"
    assert mask_text("my password is [redacted]")[0] == "my password is [redacted]"
    assert json.loads(mask_text(json.dumps({"q": "my password hunter2"}))[0])["q"] == "my password [redacted]"
    got = json.loads(mask_text(json.dumps({"q": "password is hunter2"}))[0])["q"]
    assert "hunter2" not in got and got == "password is [redacted]"
    assert mask_text("the token is abc123")[0] == "the token is [redacted]"


def test_masking_is_idempotent():
    from lucytop.plane.store import mask_text
    samples = ["my password is hunter2 ok", "passwd hunter2", "password: x", "the token is abc123", "api key was k9",
               'password="x y"', "GITHUB_TOKEN=ghp_abcdefgh12345678", "Authorization: Bearer abc.def",
               "postgres://u:pw@db:5432", "secret is swordfish; token was t", '{"q": "my password is hunter2"}',
               "my password is", "password"]
    for text in samples:
        once = mask_text(text)[0]
        assert mask_text(once)[0] == once, text


def test_masked_json_strings_stay_valid():
    import json
    from lucytop.plane.store import mask_text
    for line, secret in [('echo "my password is hunter2"', "hunter2"), ("the token is abc123", "abc123"),
                         ('my password "hunter2"', "hunter2"), ("my password 'hunter2' ok", "hunter2"),
                         ('password is "two words" here', "two words")]:
        for doc in (json.dumps({"q": line, "k": "it's"}), json.dumps([line, "x"]), json.dumps({"q": {"deep": line}})):
            out = mask_text(doc)[0]
            parsed = json.loads(out)
            assert secret not in out and "[redacted]" in out, (line, out)
            assert mask_text(out)[0] == out
            assert json.dumps(parsed) == out or json.loads(out) == parsed
    assert mask_text('my password "hunter2"')[0] == 'my password "[redacted]"'
    assert mask_text('{"q": "my password ", "k": "v"}')[0] == '{"q": "my password ", "k": "v"}'
