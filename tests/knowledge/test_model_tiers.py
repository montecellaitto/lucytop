"""K-f (plan 35 correction 5, design 38 §4): the right model for each background task. log_summary on haiku;
memory_text (file_summary, memory_propose, memory_fragment) on sonnet with a local fallback that is never metered; a
memory_judge profile on the default (strongest) model for coalesce, reflection and self-modification. Config values,
editable in Settings (provider, model, fallbacks), never their role, needs or timeout."""
import lucytop.core.config as lucy_config
import lucytop.llm.gateway as lucy_llm
import lucytop.llm.recipes as lucy_recipes
import lucytop.plane.tasks as lucy_tasks


def test_profiles_split_by_task():
    p = lucy_llm.profile
    assert p("log_summary")["model"] == "haiku" and p("lazy_classify")["model"] == "haiku"
    assert p("memory_text")["model"] == "sonnet" and p("memory_text")["needs"] == ["notools"]
    assert lucy_llm.route("memory_text") == [("claude", "sonnet"), ("ollama", None)]
    assert all(m is False for _, _, m in lucy_llm._routes("memory_text")[1:])   # the local fallback, never metered
    assert lucy_llm.billing("ollama") not in lucy_llm.METERED
    judge = p("memory_judge")
    assert judge["model"] is None and judge["role"] == "task" and judge["needs"] == ["notools"]   # the default model
    assert judge["provider"] == "claude" and judge["max_in_bytes"] >= p("memory_text")["max_in_bytes"]
    defs = lucy_tasks.definitions()
    assert defs["memory_coalesce"]["profile"] == "memory_judge"
    assert {defs[n]["profile"] for n in ("file_summary", "memory_propose", "memory_fragment")} == {"memory_text"}
    assert defs["log_summary"]["profile"] == "log_summary"
    for name in ("memory_judge", "memory_text", "log_summary"):   # owner edits through Settings `=`
        assert lucy_config.spec(f"lucytop.yaml:llm.profiles.{name}.model") is not None
        assert lucy_config.spec(f"lucytop.yaml:llm.profiles.{name}.role") is None   # locked (DENIED)
    assert lucy_recipes.validate(lucy_recipes.recipe("memory_judge")) == []
