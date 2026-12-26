from examreview.rules import RuleEngine


def test_fast_check_flags_phone():
    assert "Mobile phone visible" in RuleEngine.fast_check({"phone": {"visible": True}})


def test_fast_check_flags_multiple_items():
    observation = {
        "phone": {"visible": True},
        "tablet": {"visible": True},
        "watch": {"visible": False},
        "headphones": {"visible": False},
        "books": {"visible": False},
        "notes": {"visible": False},
    }
    violations = RuleEngine.fast_check(observation)
    assert "Mobile phone visible" in violations
    assert "Tablet visible" in violations
    assert len(violations) == 2


def test_fast_check_empty_when_nothing_visible():
    observation = {
        "phone": {"visible": False},
        "tablet": {"visible": False},
        "watch": {"visible": False},
        "headphones": {"visible": False},
        "books": {"visible": False},
        "notes": {"visible": False},
    }
    assert RuleEngine.fast_check(observation) == []


def test_fast_check_tolerates_missing_keys():
    assert RuleEngine.fast_check({}) == []


def test_is_clean_true_for_empty_observation():
    assert RuleEngine.is_clean({"people": 1, "screen": {"visible": True, "description": ""}})


def test_is_clean_false_when_anything_notable():
    assert not RuleEngine.is_clean({"people": 2})
    assert not RuleEngine.is_clean({"looking_away": True})
    assert not RuleEngine.is_clean({"other_people": {"visible": True}})
    assert not RuleEngine.is_clean({"screen": {"visible": True, "description": "ChatGPT open in browser"}})
    assert not RuleEngine.is_clean({"phone": {"visible": True}})
    assert not RuleEngine.is_clean({"error": "malformed_model_response"})


def test_normalize_decision_coerces_bad_values():
    d = RuleEngine.normalize_decision({"classification": "Cheating!", "tag": "Phone Use", "evidence": "x", "confidence": "high"})
    assert d["classification"] == "suspicious"
    assert d["tag"] == "phone"
    assert d["evidence"] == ["x"]
    assert d["confidence"] == 0.0
    assert RuleEngine.normalize_decision({"classification": "NORMAL", "tag": "phone"})["tag"] == "normal"
    assert RuleEngine.normalize_decision("nonsense")["classification"] == "suspicious"


# ---- screen recordings: blocklist + model flags

from pathlib import Path

from examreview.config import AppConfig
from examreview.rules import blocklist_hits, parse_blocklist

REPO_BLOCKLIST = parse_blocklist((Path(__file__).resolve().parent.parent / "blocklist.txt").read_text())


def _screen(**kw):
    obs = {"windows": [], "browser_tabs": [], "urls": [], "description": "",
           "communication_app": {"visible": False}, "ai_tool": {"visible": False},
           "online_doc_sharing": {"visible": False}}
    obs.update(kw)
    return obs


def test_blocklist_matches_tabs_urls_and_windows():
    assert blocklist_hits(_screen(browser_tabs=["Discord | #general"]), REPO_BLOCKLIST)[0][1] == "discord"
    assert blocklist_hits(_screen(urls=["https://chatgpt.com/c/abc"]), REPO_BLOCKLIST)[0][1] == "chatgpt"
    assert blocklist_hits(_screen(windows=[{"app": "Obsidian", "title": "notes"}]), REPO_BLOCKLIST)[0][1] == "obsidian"
    assert blocklist_hits(_screen(urls=["google.com/search?q=nmap&udm=50"]), REPO_BLOCKLIST)[0][1] == "aimode"


def test_blocklist_ignores_allowed_screens_and_partial_words():
    allowed = _screen(
        windows=[{"app": "VirtualBox", "title": "kali-linux [Running]"}, {"app": "Edge", "title": "Combined.pdf"}],
        browser_tabs=["Final CTF", "Exam", "CyberChef", "steams of data"],
        urls=["https://examena.edutechonline.com/exam", "https://gtfobins.github.io/"],
        description="Student uses Copilot button? no - mentions discord only in description",
    )
    assert blocklist_hits(allowed, REPO_BLOCKLIST) == []


def test_blocked_site_is_violation_without_llm(tmp_path):
    engine = RuleEngine(AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt"))
    engine.llm_check = lambda *a: (_ for _ in ()).throw(AssertionError("LLM must not be called"))
    d = engine.evaluate_frame(_screen(windows=[{"app": "Chrome", "title": "(3) WhatsApp"}]), "rules")
    assert d["classification"] == "violation" and d["tag"] == "whatsapp"
    assert "whatsapp" in d["evidence"][0]


def test_a_name_only_in_a_background_tab_goes_to_the_rule_model(tmp_path):
    engine = RuleEngine(AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt"))
    asked = []
    engine.llm_check = lambda obs, rules: asked.append(obs) or {"classification": "normal", "tag": "normal"}
    tab = _screen(windows=[{"app": "Firefox", "title": "Final CTF"}], browser_tabs=["Final CTF", "(3) WhatsApp"])
    assert engine.evaluate_frame(tab, "rules")["classification"] == "normal"
    assert asked and "WhatsApp" in str(asked[0])  # the model still sees the tab, and the rules say a background tab is fine
    front = {**tab, "windows": [{"app": "Firefox", "title": "(3) WhatsApp"}]}
    assert engine.evaluate_frame(front, "rules")["tag"] == "whatsapp"


def test_allowed_screen_is_clean_and_model_flags_are_not():
    assert RuleEngine.is_clean(_screen(browser_tabs=["CyberChef"], description="Decoding base64"))
    assert not RuleEngine.is_clean(_screen(ai_tool={"visible": True, "name": "unknown chatbot"}))
    assert not RuleEngine.is_clean(_screen(communication_app={"visible": True}))
    assert not RuleEngine.is_clean(_screen(online_doc_sharing=True))


def test_model_flag_without_blocklist_match_goes_to_llm(tmp_path):
    engine = RuleEngine(AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt"))
    engine.llm_check = lambda obs, rules: {"classification": "suspicious", "tag": "ai"}
    d = engine.evaluate_frame(_screen(ai_tool={"visible": True, "name": "sidebar assistant"}), "rules")
    assert d["classification"] == "suspicious"


def test_google_ai_overview_is_violation_without_llm(tmp_path):
    engine = RuleEngine(AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt"))
    engine.llm_check = lambda *a: (_ for _ in ()).throw(AssertionError("LLM must not be called"))
    d = engine.evaluate_frame(_screen(google_ai_overview=True, browser_tabs=["nmap flags - Google Search"]), "rules")
    assert d["classification"] == "violation" and d["tag"] == "aioverview"
    assert RuleEngine.is_clean(_screen(google_ai_overview=False, browser_tabs=["nmap flags - Google Search"]))


def test_rule_llm_uses_rule_model_and_changing_it_marks_rules_stale(tmp_path, monkeypatch):
    from examreview import rules as rules_mod
    from examreview.exams import decision_hash

    seen = {}

    class FakeClient:
        def __init__(self, host=None, **kw):
            pass

        def chat(self, model, **kw):
            seen["model"] = model
            return {"message": {"content": '{"classification": "suspicious", "tag": "ai"}'}}

    monkeypatch.setattr(rules_mod.ollama, "Client", FakeClient)
    cfg = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt", model="vision:7b", rule_model="text:14b")
    RuleEngine(cfg).evaluate_frame(_screen(ai_tool={"visible": True}), "rules")
    assert seen["model"] == "text:14b"

    before = decision_hash(cfg, "rules")
    cfg.rule_model = "other:32b"
    assert decision_hash(cfg, "rules") != before


def test_violation_downgraded_when_model_says_nothing_prohibited_is_open():
    d = RuleEngine.normalize_decision({"classification": "violation", "prohibited_tool_open": False, "tag": "copilot"})
    assert d["classification"] == "suspicious"
    assert RuleEngine.normalize_decision({"classification": "violation", "prohibited_tool_open": True})["classification"] == "violation"



def test_vision_caps_answer_length_retries_broken_json_and_never_caches_it(tmp_path, monkeypatch):
    from examreview import vision as vision_mod
    from examreview.cache import AnalysisCache
    from examreview.vision import VisionAnalyzer

    img = tmp_path / "f.jpg"
    img.write_bytes(b"not really a jpeg, only hashed")
    answers, calls = [], []

    class FakeClient:
        def __init__(self, host=None, timeout=None):
            assert timeout  # every request has a time limit

        def chat(self, **kw):
            calls.append(kw["options"]["num_predict"])
            return {"message": {"content": answers.pop(0)}}

    monkeypatch.setattr(vision_mod.ollama, "Client", FakeClient)
    cfg = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt", retry_backoff_seconds=0)
    cfg.ensure_dirs()
    va = VisionAnalyzer(cfg, AnalysisCache(cfg.cache_dir))

    answers[:] = ['{"windows": [{"app": "x", "title": "y"}, {"app"', '{"windows": [], "description": "ok"}']
    assert va.analyze_frame(img)["description"] == "ok"       # truncated once, then fine
    assert calls == [cfg.vision_max_tokens, cfg.vision_max_tokens * 2]   # retry has room for a longer answer
    assert va.analyze_frame(img)["description"] == "ok" and len(calls) == 2   # cached

    img.write_bytes(b"another frame")
    answers[:] = ['{"broken', '{"still broken']
    assert va.analyze_frame(img)["error"] == "malformed_model_response"
    answers[:] = ['{"description": "second run"}']
    assert va.analyze_frame(img)["description"] == "second run"   # the error was not cached


def test_examena_flag_is_ignored_but_real_tools_are_not(tmp_path):
    engine = RuleEngine(AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt"))
    engine.llm_check = lambda *a: (_ for _ in ()).throw(AssertionError("LLM must not be called"))
    examena = _screen(
        browser_tabs=["Exam"], urls=["https://examena.edutechonline.com/#/examapp/Question"],
        online_doc_sharing={"visible": True, "name": "Examena", "evidence": "examena.edutechonline.com is sharing your screen"},
        communication_app={"visible": True, "name": "Screen sharing", "evidence": "Examena sharing bar with Stop sharing"},
    )
    assert engine.evaluate_frame(examena, "rules")["classification"] == "normal"
    # a blocked site next to Examena is still caught
    assert engine.evaluate_frame({**examena, "urls": [*examena["urls"], "https://discord.com/channels/1"]}, "rules")["tag"] == "discord"


def test_ask_gemini_button_is_not_a_violation_but_real_use_is(tmp_path):
    engine = RuleEngine(AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt"))
    engine.llm_check = lambda *a: {"classification": "violation", "prohibited_tool_open": True, "tag": "gemini"}
    ev = lambda obs: engine.evaluate_frame(obs, "rules")

    # How the vision model actually reports the toolbar button (seen in real recordings):
    button_cases = [
        _screen(windows=[{"app": "Microsoft Edge", "title": "Ask Gemini"}], browser_tabs=["Ask Gemini"],
                urls=["https://ask.gemini.com/"],
                ai_tool={"visible": True, "name": "Ask Gemini", "evidence": "The tab 'Ask Gemini' is open."}),
        _screen(ai_tool={"visible": True, "name": "Ask Gemini", "evidence": "Icon in the browser toolbar"}),
        _screen(ai_tool={"visible": True, "name": "AI Mode", "evidence": "AI Mode button is visible in the browser"}),
        _screen(windows=[{"app": "Microsoft Word", "title": "Ask Gemini"}]),
    ]
    for obs in button_cases:
        assert ev(obs)["classification"] == "normal", obs

    # Actually open / chatting:
    assert ev(_screen(urls=["https://gemini.google.com/app/1f2e"]))["tag"] == "gemini"
    assert ev(_screen(browser_tabs=["ChatGPT"], urls=["https://chatgpt.com/c/1"]))["tag"] == "chatgpt"
    assert ev(_screen(browser_tabs=["Google Gemini"]))["tag"] == "gemini"  # only a tab: the rule model decides
    assert ev(_screen(urls=["https://www.google.com/search?q=nmap&udm=50"]))["tag"] == "aimode"
    panel = _screen(ai_tool={"visible": True, "name": "Ask Gemini",
                             "evidence": "Gemini side panel open with an answer about decrypting the hash"})
    assert ev(panel)["classification"] == "violation"   # in use: goes to the rule model


REPEAT_LIMIT = "prediction aborted, token repeat limit reached"


def test_vision_repeat_limit_error_marks_frame_instead_of_stopping_the_exam(tmp_path, monkeypatch):
    # Ollama 0.40+ aborts a looping answer with HTTP 500 instead of running to the token cap.
    # That is a bad answer for one frame, not an outage, so it must not raise.
    from examreview import vision as vision_mod
    from examreview.cache import AnalysisCache
    from examreview.vision import VisionAnalyzer

    img = tmp_path / "f.jpg"
    img.write_bytes(b"frame that makes the model loop")
    calls = []

    class FakeClient:
        def __init__(self, host=None, timeout=None):
            pass

        def chat(self, **kw):
            calls.append(1)
            raise vision_mod.ollama.ResponseError(REPEAT_LIMIT, 500)

    monkeypatch.setattr(vision_mod.ollama, "Client", FakeClient)
    cfg = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt", retry_backoff_seconds=0)
    cfg.ensure_dirs()
    va = VisionAnalyzer(cfg, AnalysisCache(cfg.cache_dir))

    result = va.analyze_frame(img)
    assert result["error"] == "model_repetition_loop"
    assert len(calls) == 2                      # one retry, like broken JSON
    va.analyze_frame(img)
    assert len(calls) == 4                      # not cached


def test_vision_other_ollama_errors_still_stop_the_run(tmp_path, monkeypatch):
    from examreview import vision as vision_mod
    from examreview.cache import AnalysisCache
    from examreview.vision import OllamaUnavailableError, VisionAnalyzer
    import pytest

    img = tmp_path / "f.jpg"
    img.write_bytes(b"x")

    class FakeClient:
        def __init__(self, host=None, timeout=None):
            pass

        def chat(self, **kw):
            raise vision_mod.ollama.ResponseError("model 'qwen2.5vl:7b' not found", 404)

    monkeypatch.setattr(vision_mod.ollama, "Client", FakeClient)
    cfg = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt", retry_backoff_seconds=0)
    cfg.ensure_dirs()
    with pytest.raises(OllamaUnavailableError):
        VisionAnalyzer(cfg, AnalysisCache(cfg.cache_dir)).analyze_frame(img)


def test_rules_repeat_limit_error_uses_fallback_decision(tmp_path, monkeypatch):
    from examreview import rules as rules_mod
    from examreview.rules import FALLBACK_DECISION

    class FakeClient:
        def __init__(self, host=None, **kw):
            pass

        def chat(self, **kw):
            raise rules_mod.ollama.ResponseError(REPEAT_LIMIT, 500)

    monkeypatch.setattr(rules_mod.ollama, "Client", FakeClient)
    cfg = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt", retry_backoff_seconds=0)
    d = RuleEngine(cfg).evaluate_frame(_screen(ai_tool={"visible": True}), "rules")
    assert d["classification"] == RuleEngine.normalize_decision(dict(FALLBACK_DECISION))["classification"]


def test_rules_requests_ask_for_a_small_context(tmp_path, monkeypatch):
    # With both models on one GPU, the 14B at Ollama's default context (8192 x 4 slots)
    # did not fit beside the busy vision model; Ollama then waited forever to evict it.
    from examreview import rules as rules_mod

    seen = {}

    class FakeClient:
        def __init__(self, host=None, **kw):
            pass

        def chat(self, options=None, **kw):
            seen.update(options or {})
            return {"message": {"content": '{"classification": "normal", "tag": "normal"}'}}

    monkeypatch.setattr(rules_mod.ollama, "Client", FakeClient)
    cfg = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt")
    RuleEngine(cfg).evaluate_frame(_screen(ai_tool={"visible": True}), "rules")
    assert seen["num_ctx"] == cfg.rule_num_ctx == 4096
    assert seen["num_predict"] == cfg.rule_max_tokens


# --- verifier fixes -------------------------------------------------------------------------

from examreview.rules import flag_ignored_because


def test_allowed_tool_is_judged_by_its_name_not_by_evidence_mentioning_examena():
    assert flag_ignored_because({"name": "Examena", "evidence": "sharing bar"}, REPO_BLOCKLIST) == "allowed"
    v = {"name": "Perplexity", "evidence": "Perplexity answer open in a tab next to the Examena exam"}
    assert flag_ignored_because(v, REPO_BLOCKLIST) is None


def test_control_words_do_not_hide_a_real_tool_that_is_open():
    # Seen in the Nov 2026 run (Ang Kiat Heng Alan, clip 18): dropped as a "button", classified normal.
    v = {"name": "Claude", "evidence": "The URL in the browser's address bar points to Claude AI."}
    assert flag_ignored_because(v, REPO_BLOCKLIST) is None
    assert flag_ignored_because({"name": "Gemini", "evidence": "Gemini side panel is open"}, REPO_BLOCKLIST) is None


def test_button_labels_are_still_ignored():
    # The model calls the "Ask Gemini" toolbar button a tab or window (~1,400 frames in the run).
    for ev in ("The tab 'Ask Gemini' is open.", "The 'Ask Gemini' window is open.", "Ask Gemini"):
        assert flag_ignored_because({"name": "Ask Gemini", "evidence": ev}, REPO_BLOCKLIST) == "button"
    assert flag_ignored_because({"name": "Gemini", "evidence": "The Gemini logo is visible top right."},
                                REPO_BLOCKLIST) == "button"
    # ...unless it is being used.
    v = {"name": "Ask Gemini", "evidence": "Gemini answered the typed question"}
    assert flag_ignored_because(v, REPO_BLOCKLIST) is None


def test_button_text_inside_urls_is_not_a_blocklist_match():
    assert blocklist_hits(_screen(urls=["https://www.google.com/search?q=Ask+Gemini"]), REPO_BLOCKLIST) == []
    assert blocklist_hits(_screen(urls=["https://ask.gemini.io/challenges#Wireless"]), REPO_BLOCKLIST) == []
    assert blocklist_hits(_screen(urls=["https://gemini.google.com/app"]), REPO_BLOCKLIST)[0][1] == "gemini"


def test_new_outlook_address_is_email():
    hits = blocklist_hits(_screen(urls=["https://outlook.cloud.microsoft/mail/inbox/id/AAQ"]), REPO_BLOCKLIST)
    assert hits and hits[0][1] == "email"


def test_unreadable_frame_is_suspicious_without_a_model_call(tmp_path, monkeypatch):
    from examreview import rules as rules_mod

    class NoCalls:
        def __init__(self, *a, **k):
            raise AssertionError("the rule model must not be asked about an unreadable frame")

    monkeypatch.setattr(rules_mod.ollama, "Client", NoCalls)
    cfg = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt")
    d = RuleEngine(cfg).evaluate_frame({**_screen(), "error": "malformed_model_response"}, "rules")
    assert d["classification"] == "suspicious" and d["tag"] == "unreadable"


def test_decision_cache_depends_on_the_blocklist(tmp_path, monkeypatch):
    from examreview import rules as rules_mod
    from examreview.cache import AnalysisCache

    calls = []

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def chat(self, **kw):
            calls.append(1)
            return {"message": {"content": '{"classification": "suspicious", "tag": "ai"}'}}

    monkeypatch.setattr(rules_mod.ollama, "Client", FakeClient)
    bl = tmp_path / "b.txt"
    bl.write_text("button: ask gemini\n")
    cfg = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt", blocklist_path=bl)
    cache = AnalysisCache(tmp_path / "dc")
    obs = _screen(ai_tool={"visible": True, "name": "Copilot", "evidence": "Ask Copilot pane answer"})
    RuleEngine(cfg, decision_cache=cache).evaluate_frame(obs, "rules")
    RuleEngine(cfg, decision_cache=cache).evaluate_frame(obs, "rules")
    assert len(calls) == 1                              # same blocklist: cached
    bl.write_text("button: ask gemini, ask copilot\n")
    RuleEngine(cfg, decision_cache=cache).evaluate_frame(obs, "rules")
    assert len(calls) == 2                              # blocklist changed: judged again


def test_sharing_bar_with_a_generic_name_is_allowed_but_a_named_blocked_tool_is_not():
    v = {"name": "Screen sharing", "evidence": "examena.edutechonline.com is sharing your screen"}
    assert flag_ignored_because(v, REPO_BLOCKLIST) == "allowed"
    v = {"name": "Discord", "evidence": "Discord screen sharing next to examena.edutechonline.com"}
    assert flag_ignored_because(v, REPO_BLOCKLIST) is None


def test_confidence_is_kept_between_0_and_1():
    def conf(v):
        return RuleEngine.normalize_decision({"classification": "violation", "confidence": v})["confidence"]
    assert [conf(v) for v in (0, 0.8, 1, 10, 100, "95")] == [0, 0.8, 1, 0.1, 1, 0.95]
    assert [conf(v) for v in (2, 3, -1, 10000, float("nan"))] == [None] * 5


# --- broken judging answers, and judging on several servers (15 December 2026) ---------------


def _rule_engine(tmp_path, monkeypatch, replies, **config):
    from examreview import rules as rules_mod

    calls = []

    class FakeClient:
        def chat(self, options=None, **kw):
            calls[-1]["num_predict"] = options["num_predict"]
            return {"message": {"content": replies[min(len(calls), len(replies)) - 1]}}

    def client(host, timeout):
        calls.append({"host": host})
        return FakeClient()

    monkeypatch.setattr(rules_mod.engine, "client", client)
    cfg = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt", retry_backoff_seconds=0, **config)
    return RuleEngine(cfg), cfg, calls


def test_a_cut_off_judging_answer_is_asked_again_with_more_room(tmp_path, monkeypatch):
    rules, cfg, calls = _rule_engine(tmp_path, monkeypatch, ['{"what_is_open": "a', '{"classification": "normal"}'])
    d = rules.evaluate_frame(_screen(ai_tool={"visible": True}), "rules")
    assert d["classification"] == "normal"
    assert [c["num_predict"] for c in calls] == [cfg.rule_max_tokens, cfg.rule_max_tokens * 2]


def test_judging_answers_that_stay_broken_are_flagged_for_the_reviewer(tmp_path, monkeypatch):
    from examreview.rules import FALLBACK_DECISION
    rules, cfg, calls = _rule_engine(tmp_path, monkeypatch, ['{"what_is_open": "a'])
    d = rules.evaluate_frame(_screen(ai_tool={"visible": True}), "rules")
    assert d["classification"] == "suspicious" and d["rule"] == FALLBACK_DECISION["rule"]
    assert len(calls) == cfg.max_retries


def test_judging_uses_every_vllm_server_but_only_one_ollama(tmp_path, monkeypatch):
    for name, expected in (("vllm", {"http://a", "http://b"}), ("ollama", {"http://c"})):
        monkeypatch.setenv("EXAMREVIEW_ENGINE", name)
        rules, _, calls = _rule_engine(tmp_path, monkeypatch, ['{"classification": "normal"}'],
                                       vision_hosts=["http://a", "http://b"], ollama_host="http://c")
        for _ in range(4):
            rules.evaluate_frame(_screen(ai_tool={"visible": True}), "rules")
        assert {c["host"] for c in calls} == expected
        assert sum(rules.hosts._busy) == 0
