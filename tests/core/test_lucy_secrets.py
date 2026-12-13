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
