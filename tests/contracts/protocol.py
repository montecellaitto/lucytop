#!/usr/bin/env python3
"""The reference part of docs/message-protocol.md, made from the registry and the schemas.

    python3 tests/contracts/protocol.py      # write it into the document after changing either
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/"src"), str(Path(__file__).resolve().parent)]
import contract  # noqa: E402
import lucytop.storage.message as lucy_message  # noqa: E402

DOC = ROOT/"docs"/"message-protocol.md"
BEGIN, END = "<!-- reference: made by tests/contracts/protocol.py -->\n", "<!-- end of the reference -->\n"
FAMILY = {"speech": "Speech: what participants say to each other", "mind": "Mind: what changes in the graph of ideas",
          "world": "World: what the machine does, and what is done to it", "control": "Control: what you decide, and what follows from it",
          "plumbing": "Plumbing: how the parts ask each other for things"}


def kind_of(shape):
    """A field's type in a few characters."""
    if "$ref" in shape:
        return shape["$ref"].rsplit("/", 1)[1]
    if "enum" in shape:
        return " / ".join(f"`{v}`" for v in shape["enum"])
    types = shape.get("type", "any")
    types = [types] if isinstance(types, str) else types
    if "array" in types:
        return "list of "+kind_of(shape.get("items", {}))
    return " or ".join("nothing" if t == "null" else t for t in types)


def fields(shape):
    need = shape.get("required", ())
    out = [f"`{n}`{' **needed**' if n in need else ''} {kind_of(s)}" for n, s in shape.get("properties", {}).items()]
    either = [" and ".join(f"`{n}`" for n in o["required"]) for o in shape.get("oneOf", ()) if set(o) == {"required"}]
    return "; ".join(out)+(f". Needs either {', or '.join(either)}" if either else "")


def reference():
    out = []
    for family in contract.FAMILIES:
        out.append(f"### {FAMILY[family]}\n")
        for k in lucy_message.kinds().values():
            if k.family != family:
                continue
            shape = contract.body_schema(k.name)
            facts = [k.lane, "from "+(", ".join(f"`{s}`" for s in k.sender) if "any" not in k.sender else "any part"),
                     f"to {'everyone' if k.to == 'all' else f'`{k.to}`' if k.to else 'whoever it answers, or as given'}"]
            facts += ["wants one `response`"]*k.ask+["may start a chain"]*k.root
            out.append(f"**`{k.name}`**"+(f" (first used in {k.since})" if k.since else "")+f": {'; '.join(facts)}.")
            if len(k.topics) > 1:
                out.append("Topics: "+", ".join(f"`{t}`" for t in k.topics[1:])+".")
            if shape.get("description"):
                out.append(shape["description"])
            for part in [shape] if "properties" in shape else [p for p in shape.get("oneOf", ()) if "properties" in p]:
                out.append(f"Body: {fields(part)}."+(f" {part['description']}" if part is not shape and part.get("description") else ""))
            if "properties" not in shape and "oneOf" not in shape:
                out.append("Body: an object whose fields aren't fixed; nothing of it is kept.")
            out.append("\n```json\n"+json.dumps(shape["examples"][0], ensure_ascii=False)+"\n```\n")
    return "\n".join(out)


def document(text):
    head, rest = text.split(BEGIN)
    return head+BEGIN+"\n"+reference()+"\n"+END+rest.split(END)[1]


if __name__ == "__main__":
    DOC.write_text(document(DOC.read_text(encoding="utf-8")), encoding="utf-8")
