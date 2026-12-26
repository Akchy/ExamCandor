"""What students may use, as a choice for each kind of app. The rules for the AI model and the list of names that are
always a violation are both written from it, so they cannot disagree."""

from pathlib import Path

RULES = (Path(__file__).resolve().parents[2] / "checker" / "rules.txt").read_text()  # what the checking method uses now
NAMES = (Path(__file__).resolve().parents[2] / "checker" / "blocklist.txt").read_text()

# labels: in the list of names. more: other words the AI model uses for the same kind. rule: the line in the rules.
GROUPS = {
    "ai": {"name": "AI tools", "examples": "ChatGPT, Gemini, Claude, Copilot, AI answers in a search",
           "labels": {"chatgpt", "claude", "gemini", "copilot", "aimode", "perplexity", "deepseek", "grok", "mistral", "metaai", "poe",
                      "qwen", "kimi", "phind"}, "more": {"aioverview", "ai"},
           "rule": "AI tools of any kind: chatbots and assistants (ChatGPT, Claude, Gemini, Copilot, Perplexity, DeepSeek, Grok and "
                   "others), and AI features inside other products, such as Google's AI Mode and the AI Overviews at the top of "
                   "Google search results."},
    "chat": {"name": "Chat, calls and remote control", "examples": "WhatsApp, Telegram, Discord, Teams, Zoom, AnyDesk",
             "labels": {"whatsapp", "telegram", "discord", "slack", "teams", "messenger", "wechat", "zoom", "meet", "remote"},
             "more": {"chat", "googlechat", "rocketchat"},
             "rule": "Messaging or chat apps and websites (WhatsApp, Telegram, Discord, Slack, Microsoft Teams, Messenger, WeChat), "
                     "voice or video calls and meetings, and remote-control apps (AnyDesk, TeamViewer)."},
    "email": {"name": "Email", "examples": "Gmail, Outlook, whoever the message is from", "labels": {"email"}, "more": set(),
              "rule": "Email, such as Gmail and Outlook."},
    "docs": {"name": "Online documents and notes apps", "examples": "Google Docs, Notion, Obsidian, HackMD, Pastebin",
             "labels": {"gdocs", "office", "notion", "pastebin", "obsidian"},
             "more": {"hackmd", "shareddoc", "gist", "overleaf", "scribd"},
             "rule": "Shared or collaborative online documents, paste sites and notes apps (Google Docs, Sheets or Slides, Office 365 "
                     "online documents, Notion, HackMD, Pastebin, Obsidian and similar)."},
    "word": {"name": "Microsoft Word", "examples": "A document that is open in Word on the computer", "labels": set(), "more": {"word"},
             "rule": "A document open in Microsoft Word."},
}
WORDS = {"allowed": "Allowed", "suspicious": "Suspicious", "violation": "Violation"}
USUAL = {"ai": "violation", "chat": "violation", "email": "violation", "docs": "violation", "word": "allowed"}
OF = {app: g for g, x in GROUPS.items() for app in x["labels"] | x["more"]}


def write(choices: dict[str, str], own: str) -> tuple[str, str]:
    """(the rules, the list of names)"""
    own = own.strip()
    if choices == USUAL and not own:
        return RULES.strip(), NAMES.strip()
    start, rest = RULES.split("ALLOWED\n", 1)
    allowed, rest = rest.split("NOT ALLOWED\n", 1)
    judging = rest.split("JUDGING\n", 1)[1]
    its = {w: ["- " + GROUPS[g]["rule"] for g in GROUPS if choices[g] == w] for w in WORDS}
    parts = [start.strip(), "ALLOWED\n\n" + allowed.strip()]
    if its["allowed"]:
        parts.append("ALSO ALLOWED IN THIS EXAM. These are always normal, even when open or in use:\n\n" + "\n".join(its["allowed"]))
    if its["suspicious"]:
        parts.append("SUSPICIOUS. When open or in use, these are suspicious, never a violation:\n\n" + "\n".join(its["suspicious"]))
    if its["violation"]:
        parts.append("NOT ALLOWED\n\n" + "\n".join(its["violation"]))
    if own:
        parts.append("FROM THE PROFESSOR. This goes before everything above:\n\n" + own)
    parts.append("JUDGING\n\n" + judging.strip())
    drop = set().union(*(GROUPS[g]["labels"] for g in GROUPS if choices[g] != "violation"))
    names = [x for x in NAMES.strip().split("\n") if x.split("#")[0].split(":")[0].strip().lower() not in drop]
    return "\n\n".join(parts), "\n".join(names)


def said(exam: dict) -> str:
    """What is allowed, in one line"""
    if exam["choices"] is None:
        return "Written as text"
    also = [x["name"] for g, x in GROUPS.items() if exam["choices"].get(g) == "allowed"]
    return f"Also allowed: {', '.join(also) or 'nothing'}{', and a note in your own words' if exam['own_words'] else ''}"


def group_of(app: str) -> str | None:
    """app: also that of a separate flag, such as email/3f2a"""
    return OF.get(app.split("/")[0])


def labels(blocked: str | None) -> set[str]:
    """The labels in a list of names, as the checking method reads them"""
    lines = (x.split("#", 1)[0] for x in (blocked or "").splitlines())
    return {x.split(":", 1)[0].strip().lower().replace(" ", "") for x in lines if ":" in x} - {"allow", "button"}
