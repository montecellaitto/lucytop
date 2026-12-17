"""docs/message-protocol.md says what the code does: its reference is the registry's, its examples run."""
import re

import pytest

import lucytop.storage.message as lucy_message
import protocol

TEXT = protocol.DOC.read_text(encoding="utf-8")


def test_the_reference_is_the_registrys():
    assert protocol.document(TEXT) == TEXT, "run: python3 tests/contracts/protocol.py"


def test_the_rules_name_what_the_code_names():
    rules = TEXT.split("## The rules")[1].split("\n3. ")[0]
    assert all(f"`{n}`" in rules for n in (*lucy_message.OWNER_ONLY, *lucy_message.DOORS))
    envelope = TEXT.split("## The envelope")[1].split("## The rules")[0]
    assert set(re.findall(r"`(\w+)`", "".join(x.split("|")[1] for x in envelope.splitlines() if x.startswith("| `")))) == \
        set(protocol.contract.schema("envelope")["properties"])


@pytest.mark.parametrize("n", range(TEXT.count("```python")))
def test_its_examples_run(n, capsys):
    exec(compile(re.findall(r"```python\n(.*?)```", TEXT, re.S)[n], "message-protocol.md", "exec"), {})
    import lucytop.storage.log as lucy_log
    from talk import kept
    assert kept() and (n == 0 or "owner:cli" in capsys.readouterr().out) and lucy_log.Log().unrecorded() == 0
