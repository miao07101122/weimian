from weimian_memory.sessions import context_from_headers


def test_reroll_suffix_maps_to_original_window():
    ctx = context_from_headers("ayu-home-chat-50cb-reroll-ff5b6133f344441098d51f3ef65a88e4", None)
    assert ctx.session == "ayu-home-chat-50cb" and ctx.reroll and ctx.memory and ctx.purpose == "chat"


def test_autonomy_is_memory_path():
    ctx = context_from_headers("ayu-home-autonomy", "ayu-home-autonomy")
    assert ctx.autonomy and ctx.memory and ctx.purpose == "autonomy"


def test_internal_callers_pass_through():
    for caller, purpose in [("memory-generation", "memory_generation"), ("code-assistant", "code_assistant"),
                            ("ayu-home-vision", "vision"), ("ayu-home-chat-test", "test")]:
        ctx = context_from_headers("s", caller)
        assert not ctx.memory and ctx.purpose == purpose


def test_plan_session_and_unknown_caller():
    assert context_from_headers("ayu-home-plan-20261101", "memory-generation").purpose == "plan"
    ctx = context_from_headers("s", "something-new")
    assert ctx.memory and ctx.purpose == "other"


def test_not_a_reroll_without_hex_id():
    ctx = context_from_headers("main-reroll-not-hex", None)
    assert ctx.session == "main-reroll-not-hex" and not ctx.reroll
