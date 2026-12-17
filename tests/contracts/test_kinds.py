"""The registry and its schemas (60 §3.3): every kind has one strict shape, with examples that pass and changes that don't."""
import copy

import contract
import pytest

import lucytop.plane.store as lucy_store
import lucytop.storage.log as lucy_log
import lucytop.storage.message as lucy_message

KINDS = lucy_message.kinds()
OWNERS = ("say", "decide", "forget", "pause", "initiative", "laws", "grant", "act", "steer", "idea.pin", "pad.input")


def test_every_kind_has_a_schema_and_every_schema_a_kind():
    assert {k.family for k in KINDS.values()} == set(contract.FAMILIES)
    for family in contract.FAMILIES:
        contract.jsonschema.Draft202012Validator.check_schema(contract.schema(family))
        assert set(contract.schema(family)["$defs"]) == {k.name for k in KINDS.values() if k.family == family}
    for k in KINDS.values():
        assert k.lane in ("durable", "live") and k.sender and k.topics[0] == k.name


@pytest.mark.parametrize("kind", KINDS)
def test_examples_pass_and_damaged_ones_do_not(kind):
    shape, ok = contract.body_schema(kind), contract.validator(kind).is_valid
    assert shape["examples"]
    for example in shape["examples"]:
        assert ok(example), example
        assert not ok("text") and not ok(None)
        for part in shape.get("oneOf", [shape]):
            for name in part.get("required", ()) if set(part.get("required", ())) <= set(example) else ():
                assert not ok({k: v for k, v in example.items() if k != name}), name
        if shape.get("additionalProperties") is False or "oneOf" in shape:
            assert not ok({**example, "surprise_field": 1})
    if KINDS[kind].lane == "durable" and kind != "selfmod":
        assert "oneOf" in shape or shape["additionalProperties"] is False   # what is kept is spelled out


def test_the_envelope():
    good = contract.schema("envelope")["examples"][0]
    assert contract.problems(good) == []
    for change in ({"src": ""}, {"src": None}, {"dst": None}, {"cause": "x"}, {"at": "now"}, {"colour": 1}, {"kind": "thought"}, {"topic": "pause.on"},
                   {"id": None}, {"src": "owner:nobody"}, {"src": "gateway:x"}, {"body": {}}):
        assert contract.problems({**copy.deepcopy(good), **change}), change


def strings(shape, path=""):
    if isinstance(shape, dict):
        if shape.get("type") == "object" or "properties" in shape:
            assert shape.get("additionalProperties") is False, path
        if shape.get("type") == "string":
            yield path, shape
        for k, v in shape.items():
            if k not in ("examples", "required"):
                yield from strings(v, f"{path}/{k}")
    elif isinstance(shape, list):
        for v in shape:
            yield from strings(v, path)


def test_no_mind_kind_takes_free_text():
    """Ideas travel as claims and links: nothing in the mind family is an open text field."""
    found = list(strings(contract.schema("mind")["$defs"]))
    assert len(found) > 40
    for path, shape in found:
        assert "pattern" in shape or shape.get("maxLength", 10**9) <= 400, path
        assert path.rsplit("/", 1)[-1] not in ("text", "body", "message", "reply", "words"), path


def test_owner_only_kinds_are_fixed_in_code():
    assert lucy_message.OWNER_ONLY == OWNERS
    assert set(OWNERS) <= {k.name for k in KINDS.values() if k.sender == ("owner",)}


@pytest.mark.parametrize("kind", [k.name for k in KINDS.values() if k.sender == ("owner",)])
def test_nobody_but_the_owner_sends_them(kind):
    for src in ("session:lucy", "session:luke", "session:mike", "librarian:mind", "tasks:runner", "tools:host", "lucytop:dashboard",
                "owner:lucy", "owner:nobody", "unknown", "ownerx", "collector"):
        with pytest.raises(lucy_log.Refused, match="owner door"):
            lucy_log.Log().append(kind, src, {}, cause=1)
        for topic in KINDS[kind].topics:
            with lucy_store.connect() as db, pytest.raises(lucy_log.Refused, match="owner door"):
                lucy_store.publish(db, topic.replace("*", "x"), "cli", {}, src=src)
    with lucy_store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    assert lucy_log.Log().read() == []


def test_a_door_is_one_the_code_knows():
    for name in lucy_message.DOORS:
        assert lucy_message.owns(lucy_message.door(name))
    with pytest.raises(lucy_log.Refused):
        lucy_message.door("lucy")


def test_one_byte_over_is_refused_never_cut(monkeypatch):
    import lucytop.core.config as lucy_config
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: 200 if key == "bus.message_bytes" else real(key, *a))
    fits = {"text": "x"*(200-len('{"text": ""}'))}
    with lucy_store.connect() as db:
        for topic in ("stream.owner", "pause.on", "observe"):
            assert lucy_store.publish(db, topic, "cli", fits)
            with pytest.raises(lucy_log.Refused, match="over the 200"):
                lucy_store.publish(db, topic, "cli", {"text": fits["text"]+"x"})
        assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 3
