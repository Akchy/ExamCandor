"""Rule-based + LLM-assisted classification of per-frame observations."""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import unquote_plus
from typing import Any, Callable

import httpx
import ollama

from examreview import engine
from examreview.cache import AnalysisCache
from examreview.config import AppConfig
from examreview.errors import OllamaUnavailableError, is_repetition_abort
from examreview.vision import HostPool

logger = logging.getLogger(__name__)

FALLBACK_DECISION: dict[str, Any] = {
    "classification": "suspicious",
    "rule": "Unable to classify - model response error",
    "evidence": [],
    "explanation": "The rule model returned a malformed response; flagged as suspicious per the "
    "uncertain-evidence rule rather than dropped.",
    "confidence": 0.0,
    "tag": "flagged",
}

UNREADABLE_DECISION: dict[str, Any] = {
    "classification": "suspicious",
    "rule": "Frame could not be analysed",
    "evidence": [],
    "explanation": "The vision model gave no usable description of this frame (broken or looping "
    "answer), so nothing could be checked. Watch the video at this moment.",
    "confidence": 0.0,
    "tag": "unreadable",
}

# The rule answer's exact shape, so the model cannot return broken JSON.
RULE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["what_is_open", "prohibited_tool_open", "classification", "rule", "evidence",
                 "explanation", "confidence", "tag"],
    "properties": {
        "what_is_open": {"type": "string"},
        "prohibited_tool_open": {"type": "boolean"},
        "classification": {"type": "string", "enum": ["normal", "suspicious", "violation"]},
        "rule": {"type": "string"},
        "evidence": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
        "explanation": {"type": "string"},
        "confidence": {"type": "number"},
        "tag": {"type": "string"},
    },
}

# Bump when the rule prompt changes, so cached decisions are not reused.
# (Not bumped for the 0-1 confidence wording: it does not touch the verdict, and a bump would
# re-run every decision of the exams already analysed.)
RULE_PROMPT_VERSION = "r6-screen-schema"

CLASSIFICATIONS = ("normal", "suspicious", "violation")

CLEAN_DECISION: dict[str, Any] = {
    "classification": "normal",
    "rule": "",
    "evidence": [],
    "explanation": "Nothing of note observed.",
    "confidence": 0.9,
    "tag": "normal",
}

# Short one-word tag for each fast-check violation, used to label it on the incident timeline.
FAST_CHECK_TAGS: dict[str, str] = {
    "Mobile phone visible": "phone",
    "Tablet visible": "tablet",
    "Smartwatch visible": "watch",
    "Headphones visible": "headphones",
    "Book/reference material visible": "book",
    "Notes visible": "notes",
}


# Observation fields the blocklist is matched against: things the student has open,
# not free-text descriptions (which may mention e.g. a Copilot button that is not in use).
_BLOCKLIST_SOURCES = (("windows", "window"), ("browser_tabs", "browser tab"), ("urls", "URL"))

Blocklist = list[tuple[str, str, "re.Pattern[str]"]]


def parse_blocklist(text: str) -> Blocklist:
    """Parse `tag: term, term` lines into (tag, term, whole-word regex) entries."""
    entries: Blocklist = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        tag, terms = line.split(":", 1)
        tag = tag.strip().lower().replace(" ", "")
        for term in terms.split(","):
            term = term.strip().lower()
            if term:
                pattern = re.compile(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", re.IGNORECASE)
                entries.append((tag, term, pattern))
    return entries


def _texts(observation: dict[str, Any]):
    """Yield (where, text) for every window, tab and URL in an observation."""
    for field, label in _BLOCKLIST_SOURCES:
        items = observation.get(field) or []
        if not isinstance(items, list):
            items = [items]
        for item in items:
            if isinstance(item, dict):
                text = " - ".join(str(v) for v in item.values() if v)
            else:
                text = str(item)
            if text.strip():
                yield label, text.strip()


ALLOW_TAG = "allow"
BUTTON_TAG = "button"
_SPECIAL_TAGS = (ALLOW_TAG, BUTTON_TAG)

# Words showing an AI tool or chat is actually in use, not just a button on screen.
_IN_USE_RE = re.compile(
    r"\b(chat|chats|chatting|conversation|answer\w*|respon\w+|repl(y|ies|ied)|prompt\w*|typ(e|ed|ing)"
    r"|asked|asking|question\w*|message\w*|generat\w+|explain\w*|summar\w+|wrote|writing)\b",
    re.IGNORECASE,
)
_SHARING_RE = re.compile(r"\bshar(e|es|ed|ing)\b", re.IGNORECASE)
# Words showing the tool itself is open (not only a control for it).
_OPEN_RE = re.compile(r"\b(open|opened|page|panel|sidebar|website|url|artifact)\b", re.IGNORECASE)
# Words showing the model only saw a control, not an open tool.
_CONTROL_RE = re.compile(
    r"\b(icon|button|toolbar|address bar|omnibox|bookmark\w*|taskbar|shortcut|logo|badge)\b", re.IGNORECASE
)


def _patterns(blocklist: Blocklist, tag: str) -> list["re.Pattern[str]"]:
    return [pattern for t, _, pattern in blocklist if t == tag]


def strip_buttons(text: str, blocklist: Blocklist) -> str:
    """Remove button labels (the `button:` line, e.g. "Ask Gemini") from screen text.

    The vision model often reports Chrome/Edge's "Ask Gemini" toolbar button as a tab or
    window title; the label alone must not count as Gemini being open.
    """
    # URLs carry labels encoded ("q=Ask+Gemini", "Ask%20Gemini").
    text = unquote_plus(text)
    for pattern in _patterns(blocklist, BUTTON_TAG):
        text = pattern.sub(" ", text)
    return text


def blocklist_hits(observation: dict[str, Any], blocklist: Blocklist, tabs: bool = True) -> list[tuple[str, str]]:
    """(evidence, tag) for each blocked term found in a window, tab or URL; one per tag.

    tabs=False leaves out browser tabs: a tab in the background is fine (the user), so a name seen only
    there is not a violation by itself. The window title and URL show the tab in front.
    """
    hits: list[tuple[str, str]] = []
    seen: set[str] = set()
    for where, text in _texts(observation if tabs else {**observation, "browser_tabs": []}):
        searchable = strip_buttons(text, blocklist)
        for tag, term, pattern in blocklist:
            if tag in _SPECIAL_TAGS:
                continue
            if tag not in seen and pattern.search(searchable):
                seen.add(tag)
                hits.append((f'"{term}" in {where}: {text[:120]}', tag))
    return hits


# Model flags that need a judgement call (they go to the rule LLM unless the blocklist
# already confirmed them).
SCREEN_FLAGS = ("communication_app", "ai_tool", "online_doc_sharing")


def flag_ignored_because(value: dict[str, Any], blocklist: Blocklist) -> str | None:
    """Why a model flag (chat app / AI tool / shared doc) says nothing prohibited, or None.

    - "allowed": it refers to a tool that is part of the exam (the `allow:` line), e.g. Examena.
    - "button": it only describes a button, icon or toolbar control (e.g. the "Ask Gemini"
      button), with no sign that the tool is open and being used (a chat, answer, typed
      question...). Real use is still judged by the rule model.
    """
    name = str(value.get("name") or "")
    evidence = str(value.get("evidence") or "")
    # Only the flagged tool's own name counts: Examena's sharing bar is on almost every
    # screen, so evidence often mentions it next to a prohibited tool.
    allow = _patterns(blocklist, ALLOW_TAG)
    if any(p.search(name) for p in allow):
        return "allowed"
    # A generically named flag ("Screen sharing") that describes Examena's sharing bar.
    if (_SHARING_RE.search(f"{name} {evidence}") and any(p.search(evidence) for p in allow)
            and not any(p.search(name) for t, _, p in blocklist if t not in _SPECIAL_TAGS)):
        return "allowed"
    if _IN_USE_RE.search(evidence):
        return None
    buttons = _patterns(blocklist, BUTTON_TAG)
    # The model often reports the "Ask Gemini" button as an open tab or window.
    if any(p.search(name) for p in buttons):
        return "button"
    # Any other tool: a control word ("address bar", "logo") only clears the flag when the
    # evidence does not also say the tool is open or name its URL.
    if _OPEN_RE.search(evidence):
        return None
    text = f"{name} {evidence}"
    if any(p.search(text) for p in buttons) or _CONTROL_RE.search(text):
        return "button"
    return None


def drop_ignored_flags(observation: dict[str, Any], blocklist: Blocklist) -> dict[str, Any]:
    """Clear model flags that say nothing prohibited (see flag_ignored_because), so they
    neither make the frame "not clean" nor reach the rule model, which would judge them."""
    out = dict(observation)
    for flag in SCREEN_FLAGS:
        value = observation.get(flag)
        if not (isinstance(value, dict) and value.get("visible")):
            continue
        reason = flag_ignored_because(value, blocklist)
        if reason:
            out[flag] = {**value, "visible": False, "ignored": reason}
    return out


def normalize_confidence(value: float) -> float | None:
    """The model's confidence as 0-1. It sometimes answers in percent (100) despite the prompt;
    anything else out of range (2, 3, -1) has no clear meaning and becomes None."""
    if 0 <= value <= 1:
        return value
    if 10 <= value <= 100:
        return value / 100
    return None


class RuleEngine:
    def __init__(
        self,
        config: AppConfig,
        rules_path: Path | None = None,
        decision_cache: AnalysisCache | None = None,
    ):
        self.config = config
        # One vLLM model both looks and judges, so judging is spread over the same servers.
        # With Ollama the rule model is on ollama_host only.
        self.hosts = HostPool((config.vision_hosts if engine.is_vllm() else []) or [config.ollama_host])
        self.rules_path = Path(rules_path or config.rules_path)
        self.decision_cache = decision_cache
        self.blocklist = self.load_blocklist()
        # Part of the decision cache key: the blocklist changes what the rule model is shown.
        self.blocklist_key = "|".join(f"{t}:{term}" for t, term, _ in self.blocklist)

    def load_blocklist(self) -> Blocklist:
        path = Path(getattr(self.config, "blocklist_path", "") or "")
        if not path.is_file():
            logger.warning("No blocklist at %s; only the model's own flags will be used.", path)
            return []
        return parse_blocklist(path.read_text())

    def load_rules(self) -> str:
        return self.rules_path.read_text()

    def save_rules(self, text: str) -> None:
        if not text.strip():
            raise ValueError("Rules text cannot be empty")
        self.rules_path.write_text(text)

    def _client(self, host: str | None = None) -> ollama.Client:
        return engine.client(host or self.config.ollama_host, self.config.request_timeout)

    @staticmethod
    def fast_hits(observation: dict[str, Any], blocklist: Blocklist | None = None) -> list[tuple[str, str]]:
        """(evidence, tag) for direct, high-confidence violations that need no LLM call."""
        hits = [(v, FAST_CHECK_TAGS.get(v, "flagged")) for v in RuleEngine.fast_check(observation)]
        if str(observation.get("google_ai_overview")).strip().lower() in ("true", "yes", "1"):
            hits.append(("Google AI Overview / AI Mode answer on screen", "aioverview"))
        if blocklist:
            hits += blocklist_hits(observation, blocklist, tabs=False)  # a tab alone goes to the rule model
        return hits

    @staticmethod
    def fast_check(observation: dict[str, Any]) -> list[str]:
        """Visible prohibited physical items (camera footage). Screen recordings use the blocklist."""
        violations = []

        if observation.get("phone", {}).get("visible"):
            violations.append("Mobile phone visible")
        if observation.get("tablet", {}).get("visible"):
            violations.append("Tablet visible")
        if observation.get("watch", {}).get("visible"):
            violations.append("Smartwatch visible")
        if observation.get("headphones", {}).get("visible"):
            violations.append("Headphones visible")
        if observation.get("books", {}).get("visible"):
            violations.append("Book/reference material visible")
        if observation.get("notes", {}).get("visible"):
            violations.append("Notes visible")

        return violations

    @staticmethod
    def is_clean(observation: dict[str, Any]) -> bool:
        """True when the observation contains nothing a rule could apply to.

        A visible screen alone is not notable (practical exams are taken at a
        computer), but any screen *content* is, since that is where chat apps,
        browsers and AI tools show up.
        """
        if observation.get("error"):
            return False
        if RuleEngine.fast_check(observation):
            return False
        try:
            if int(observation.get("people") or 0) > 1:
                return False
        except (TypeError, ValueError):
            return False
        other = observation.get("other_people") or {}
        if other.get("visible") or other.get("interaction"):
            return False
        if observation.get("looking_away"):
            return False
        for flag in SCREEN_FLAGS:
            value = observation.get(flag) or {}
            if (value.get("visible") if isinstance(value, dict) else value):
                return False
        screen = observation.get("screen") or {}
        if screen.get("communication_app") or str(screen.get("description") or "").strip():
            return False
        return True

    @staticmethod
    def normalize_decision(decision: Any) -> dict[str, Any]:
        """Coerce a model decision into the expected shape and vocabulary."""
        if not isinstance(decision, dict):
            return dict(FALLBACK_DECISION)
        cls = str(decision.get("classification") or "").strip().lower()
        if cls not in CLASSIFICATIONS:
            cls = "suspicious"  # uncertain evidence is surfaced for review, not dropped
        if cls == "violation" and str(decision.get("prohibited_tool_open")).strip().lower() in ("false", "no", "0"):
            cls = "suspicious"  # the model's own reading says nothing prohibited is open
        evidence = decision.get("evidence") or []
        if not isinstance(evidence, list):
            evidence = [str(evidence)]
        tag = str(decision.get("tag") or "").strip().lower().split()
        tag = tag[0] if tag else ("normal" if cls == "normal" else "flagged")
        try:
            confidence = normalize_confidence(float(decision.get("confidence") or 0))
        except (TypeError, ValueError):
            confidence = 0.0
        return {
            "classification": cls,
            "rule": str(decision.get("rule") or ""),
            "evidence": [str(e) for e in evidence],
            "explanation": str(decision.get("explanation") or ""),
            "confidence": confidence,
            "tag": "normal" if cls == "normal" else tag,
        }

    def _for_llm(self, observation: dict[str, Any]) -> dict[str, Any]:
        """The observation as shown to the rule model.

        - The vision model's yes/no flags are dropped: given "visible": true the rule model
          tends to rubber-stamp it (e.g. a toolbar icon becomes a violation) instead of
          reading the evidence. Flagged items are passed as "possibly_*" with their name
          and evidence only; flags already ignored (buttons, allowed tools) are left out.
        - Button labels such as "Ask Gemini" are removed from windows, tabs, URLs and the
          description, so the rule model cannot mistake the button for the open tool.
        """
        def clean(text: Any) -> str:
            return re.sub(r"\s{2,}", " ", strip_buttons(str(text), self.blocklist)).strip(" -|")

        out: dict[str, Any] = {}
        for key, value in observation.items():
            if key in SCREEN_FLAGS:
                if isinstance(value, dict) and value.get("visible"):
                    out["possibly_" + key] = {k: v for k, v in value.items() if k != "visible"}
                continue
            if key == "google_ai_overview":
                continue  # handled by the fast check
            if key in ("windows", "browser_tabs", "urls") and isinstance(value, list):
                items = []
                for item in value:
                    if isinstance(item, dict):
                        item = {k: clean(v) for k, v in item.items()}
                        if any(item.values()):
                            items.append(item)
                    elif clean(item):
                        items.append(clean(item))
                out[key] = items
            elif key == "description":
                out[key] = clean(value)
            else:
                out[key] = value
        return out

    def llm_check(self, observation: dict[str, Any], rules_text: str) -> dict[str, Any]:
        observation = self._for_llm(observation)
        prompt = f"""

Rules:

{rules_text}


Observation:

{json.dumps(observation, indent=2)}


Classify:

normal
suspicious
violation


Return JSON, filling the fields in this order:

{{
"what_is_open":"",
"prohibited_tool_open":false,
"classification":"",
"rule":"",
"evidence":[],
"explanation":"",
"confidence":0.0,
"tag":""
}}

The observation describes one frame of a screen recording. It was written by a
vision model. "possibly_..." entries are things it thought might be prohibited;
they are often wrong. Judge from their "evidence" and from the windows, tabs and
URLs.

- "violation": clear evidence that a prohibited app or site is open or in use
  (its window, page, chat or answer is on screen).
- "normal": only an icon, button, bookmark or toolbar entry of a prohibited tool
  is visible and it is not open (for example the "Ask Gemini" or "AI Mode"
  buttons in a browser); or the content is ordinary web pages, search results,
  documentation, PDFs, terminals or virtual machines. An AI tool counts only when
  its page or panel is open or someone is chatting with it.
- "suspicious": something may be prohibited but the evidence is unclear.
- "confidence": how sure you are, as a decimal from 0 to 1 (for example 0.8).
  Never a percentage and never above 1.

"what_is_open": first, in one sentence, say which windows, pages or panels are
actually open, and whether a prohibited tool appears only as an icon or button.
"prohibited_tool_open": true only if a prohibited tool's window, page, chat or
answer is open on screen. If it is false, "classification" cannot be "violation".

"tag" must be a single short lowercase word (no spaces) naming what the incident is,
for use as a label on a timeline - e.g. whatsapp, telegram, discord, email, gdocs,
notion, chatgpt, gemini, copilot, aimode, obsidian, remote. Use "normal" if
classification is normal.

"""
        last_error: Exception | None = None
        max_tokens = self.config.rule_max_tokens
        for attempt in range(1, self.config.max_retries + 1):
            slot = self.hosts.acquire()
            try:
                response = self._client(self.hosts.hosts[slot]).chat(
                    model=self.config.rule_model,
                    keep_alive=self.config.ollama_keep_alive,
                    messages=[{"role": "user", "content": prompt}],
                    format=RULE_SCHEMA,
                    options={"num_predict": max_tokens, "num_ctx": self.config.rule_num_ctx,
                             "temperature": 0},
                )
                content = response["message"]["content"]
                try:
                    return json.loads(content)
                except json.JSONDecodeError:
                    # Cut off at the token cap: the model rambled. Asked again it nearly always
                    # answers normally, so give it another try with more room before giving up.
                    logger.warning("Rule model returned malformed JSON (attempt %d/%d)", attempt, self.config.max_retries)
                    if attempt < self.config.max_retries:
                        max_tokens = self.config.rule_max_tokens * 2
                        continue
                    return dict(FALLBACK_DECISION)
            except (ollama.RequestError, ConnectionError, TimeoutError, httpx.TransportError) as exc:
                last_error = exc
                self.hosts.mark_down(slot)
                logger.warning(
                    "Rule classification request failed (attempt %d/%d): %s",
                    attempt,
                    self.config.max_retries,
                    exc,
                )
                if attempt < self.config.max_retries:
                    time.sleep(self.config.retry_backoff_seconds * attempt)
            except ollama.ResponseError as exc:
                if is_repetition_abort(exc):
                    logger.warning("Rule model looped (attempt %d): %s", attempt, exc)
                    if attempt < min(2, self.config.max_retries):
                        continue
                    return dict(FALLBACK_DECISION)
                last_error = exc
                logger.warning(
                    "Rule classification returned an error (attempt %d/%d): %s",
                    attempt,
                    self.config.max_retries,
                    exc,
                )
                if attempt < self.config.max_retries:
                    time.sleep(self.config.retry_backoff_seconds * attempt)
            finally:
                self.hosts.release(slot)

        raise OllamaUnavailableError(
            f"Could not reach Ollama model '{self.config.rule_model}' after "
            f"{self.config.max_retries} attempts: {last_error}."
        )

    def evaluate_frame(self, observation: dict[str, Any], rules_text: str) -> dict[str, Any]:
        if observation.get("error"):
            # Nothing was read from the screen; asking the rule model only produced "normal".
            return dict(UNREADABLE_DECISION)
        observation = drop_ignored_flags(observation, self.blocklist)
        hits = self.fast_hits(observation, self.blocklist)
        if hits:
            blocked = any(tag not in FAST_CHECK_TAGS.values() for _, tag in hits)
            return {
                "classification": "violation",
                "rule": "Prohibited app or website open" if blocked else "Visible prohibited item",
                "evidence": [e for e, _ in hits],
                "explanation": "Matched the blocklist: " + hits[0][0] if blocked else "Direct visible evidence",
                "confidence": 0.95,
                "tag": hits[0][1],
            }
        # A listed name only in a tab: the rule model decides whether that tab is the one being used.
        if self.config.skip_clean_frames and self.is_clean(observation) and not blocklist_hits(observation, self.blocklist):
            return dict(CLEAN_DECISION)

        key = None
        if self.decision_cache is not None:
            key = AnalysisCache.key_for_text(
                json.dumps(observation, sort_keys=True), rules_text, self.config.rule_model,
                RULE_PROMPT_VERSION, self.blocklist_key,
            )
            cached = self.decision_cache.get(key)
            if cached is not None:
                return cached

        decision = self.normalize_decision(self.llm_check(observation, rules_text))
        if key is not None and decision.get("rule") != FALLBACK_DECISION["rule"]:
            self.decision_cache.set(key, decision)
        return decision

    def evaluate_batch(
        self,
        frame_analyses: list[dict[str, Any]],
        on_progress: Callable[[int, int], None] | None = None,
        rules_text: str | None = None,
    ) -> list[dict[str, Any]]:
        if rules_text is None:
            rules_text = self.load_rules()
        results = []
        total = len(frame_analyses)

        for i, item in enumerate(frame_analyses):
            decision = self.evaluate_frame(item["analysis"], rules_text)
            results.append({"frame": item["frame"], "decision": decision})
            logger.debug("%s -> %s", item["frame"], decision.get("classification"))
            if on_progress:
                on_progress(i + 1, total)

        return results
