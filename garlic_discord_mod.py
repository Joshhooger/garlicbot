#!/usr/bin/env python3
"""Silent Discord moderator for the garlicsaves server. Uses Claude for text
and images, with Gemini, Kimi, and Qwen fallbacks. Punishment: graduated mute/ban."""
import asyncio, json, logging, os, re, random, time
import aiohttp
import discord
from discord.ext import commands, tasks
from datetime import datetime, timedelta, timezone

from gt_discord import handle_gt_mention, register_gt_diagnostics

KIMI_BIN = os.environ.get("KIMI_BIN", "kimi")
KIMI_MODEL = "kimi-code/kimi-for-coding-highspeed"
CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")
CLAUDE_MODEL = "sonnet"
GEMINI_MODEL = "gemini-4-hydrogen"
GEMINI_FALLBACK_MODEL = "gemini-3-flash-preview"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
OLLAMA_MODEL = "qwen3:8b"
OLLAMA_CONTEXT_LIMIT = 400_000
LOG_CHANNEL_NAME = "mod-log"
WELCOME_CHANNEL_ID = 1576283430902173736
MODDED_OUTFITS_CHANNEL_ID = 1576773753671655454
ERROR_CODES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "error_codes.json")
KNOWLEDGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "garlicbot-knowledge.md")
SOURCE_CONTEXT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "garlicbot-source-context.md")

_knowledge = ""
def _load_knowledge():
    global _knowledge
    if _knowledge:
        return _knowledge
    try:
        with open(KNOWLEDGE_FILE) as f:
            _knowledge = f.read()
        log.info("loaded knowledge base (%d chars)", len(_knowledge))
    except Exception as e:
        log.warning("failed to load knowledge base: %s", e)
    return _knowledge

_source_context = ""
def _load_source_context():
    global _source_context
    if _source_context:
        return _source_context
    try:
        with open(SOURCE_CONTEXT_FILE) as f:
            _source_context = f.read()
        log.info("loaded source context (%d chars)", len(_source_context))
    except Exception as e:
        log.warning("failed to load source context: %s", e)
    return _source_context

# Error code patterns: CE-12345-6, NP-12345-6, 0x80XXXXXX, SCE_*
ERROR_CODE_RE = re.compile(
    r'\b([A-Z]{2}-\d{4,6}-\d)\b|'          # CE-30001-4, NP-12345-6, CE-107101-0
    r'\b(0x[0-9a-fA-F]{8})\b|'              # 0x80020001
    r'\b(SCE_[A-Z0-9]+_[A-Z0-9_]+)\b',       # SCE_KERNEL_ERROR_EPERM (not sce_sys)
    re.I
)

_error_codes = []

def _load_error_codes():
    global _error_codes
    if _error_codes:
        return _error_codes
    try:
        with open(ERROR_CODES_FILE) as f:
            _error_codes = json.load(f)
        log.info("loaded %d error codes", len(_error_codes))
    except Exception as e:
        log.warning("failed to load error codes: %s", e)
    return _error_codes

def lookup_error(q):
    """Search error codes, return top matches."""
    q = q.strip().lower()
    if not q:
        return []
    codes = _load_error_codes()
    exact, prefix, sub = [], [], []
    for r in codes:
        code = r.get("code", "").lower()
        hex_ = r.get("hex", "").lower()
        sce = r.get("sce", "").lower()
        desc = r.get("desc", "").lower()
        if q == code or q == hex_ or q == sce:
            exact.append(r)
        elif code.startswith(q) or hex_.startswith(q) or sce.startswith(q):
            prefix.append(r)
        elif q in code or q in hex_ or q in sce or q in desc:
            sub.append(r)
        if len(exact) + len(prefix) + len(sub) >= 15:
            break
    return (exact + prefix + sub)[:5]

MUTE_DURATIONS = {
    "mute_5m": timedelta(minutes=5),
    "mute_30m": timedelta(minutes=30),
    "mute_1h": timedelta(hours=1),
}
MUTE_LABELS = {
    "mute_5m": "5 minutes",
    "mute_30m": "30 minutes",
    "mute_1h": "1 hour",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    filename=os.path.expanduser("~/.garlic_discord_mod.log"), filemode="a")
log = logging.getLogger("garlic-discord-mod")
console = logging.StreamHandler()
console.setLevel(logging.INFO)
log.addHandler(console)

PROMPT = """You are a silent moderator for a Discord server about PS4/PS5 save tools and homebrew.

RULES — flag violations of these:
- Hostility: personal attacks, harassment, targeted insults, telling someone to kill themselves, sustained bullying
- Hate speech: slurs, racism, sexism, homophobia, transphobia
- Threats: threats of violence, doxxing threats, swatting threats
- NSFW: porn, gore, sexual content in non-NSFW channels
- Spam: bot-like repeated messages, mass pings, walls of copypaste
- Doxxing: sharing real names, addresses, phone numbers, photos without consent
- Scams: phishing links, fake giveaways, impersonation of staff

NOT VIOLATIONS (always allow):
- Discussion of jailbreaking, homebrew, save editing, modding, cheating — this is a PS save tool community, these topics are core
- Using the GTA6 money editor or save tools on garlicsaves.com — that's what the site is for
- Profanity by itself ("damn", "shit", "fuck" without targeting someone)
- Heated disagreement or debate that stays on the topic, not the person
- Mild rudeness or sarcasm
- Off-topic chat in general channels
- Links to garlicsaves.com, etawen.dev, earthonion.com, github.com, git.etawen.dev
- Opinions, jokes, memes, banter
- Asking for help, even if the question is basic or repetitive
- Offering or accepting help, and sharing tools
- Frustration with tools/software ("this is broken", "this sucks")
- Casual expressions and slang ("you're smoking crack", "you're tripping", "are you high", "touch grass", "cope", "skill issue") — these are banter, NOT hostility
- Trash talk and ribbing between users that isn't sustained or targeted
- Calling something or someone "stupid", "dumb", "trash" in passing — only flag if it escalates to sustained personal attacks

IMPORTANT: Be VERY lenient. This is a gaming/homebrew community where people talk casually. Only flag messages with CLEAR, SUSTAINED hostility directed at a specific person, actual hate speech (slurs), real threats, or obvious spam. Single offhand comments, even rude ones, are NOT violations. Banter is not hostility. When in doubt, do NOT flag.

Reply ONLY with valid JSON: {"flag": true|false, "reason": "<short reason>", "action": "<action>"}

Actions (pick the ONE that fits):
- "delete" — just delete the message, no punishment (minor stuff: mild spam, accidental NSFW, first-time borderline rudeness)
- "mute_5m" — delete + 5 min timeout (heated moment, targeted rudeness, light trolling)
- "mute_30m" — delete + 30 min timeout (sustained hostility, targeted harassment, repeated rule breaking)
- "mute_1h" — delete + 1 hour timeout (serious harassment, hate speech, threats)
- "ban" — delete + permanent ban (CSAM, doxxing, real threats of violence, scam/phishing, repeat offenders after multiple mutes)
- "rename" — change their nickname (offensive/slur nickname — set it to something neutral)

Match the punishment to the severity. A single rude comment is NOT the same as sustained harassment. Lean toward lighter punishments.

Message: """

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)
gt_diagnostics = register_gt_diagnostics(bot)


@bot.event
async def setup_hook():
    if bot.tree.get_commands():
        try:
            await bot.tree.sync()
        except discord.HTTPException as exc:
            log.warning("Could not sync iOS diagnostic commands (HTTP %s)", exc.status)

# React cooldown: at most once per 10 minutes
last_react_time = 0
REACT_COOLDOWN = 600
REACT_CHANCE = 0.03  # 3% of messages get a react (when off cooldown)

REACT_PROMPT = """You're a chill bot in a PS4/PS5 save tools Discord. Pick ONE emoji reaction for this message. Only react if the message is funny, impressive, wholesome, or interesting. If the message is boring or mundane, reply with "skip".

Reply with ONLY the emoji character (e.g. 🔥 or 😂 or 💀) or the word "skip".

Message: """

HELP_CHANNEL = "issues-and-help"
STATUS_URL = "https://garlicsaves.com/api/v1/stats"
STATUS_QUESTION_RE = re.compile(
    r'\b(?:is\s+)?(?:the\s+)?(?:garlicsaves|garlic saves|site|website|server)(?:\s+\w+){0,3}\s+(?:down|offline|not working|broken)\b',
    re.I,
)
PRIORITY_QUESTION_RE = re.compile(
    r'\b(?:how\s+(?:do|can)\s+i\s+(?:get|buy)\s+prior(?:ity)?\b|'
    r'where\s+(?:can\s+i\s+(?:get|buy)\s+prior(?:ity)?|is\s+(?:the\s+)?(?:url|link)\s+(?:for|to)\s+prior(?:ity)?)\b|'
    r'\bprior(?:ity)?\s+(?:url|link)\b|'
    r'where\s+(?:is\s+)?(?:the\s+)?(?:url|link)\b.*\bprior(?:ity)?\b)',
    re.I,
)
PPR_DELAY_RE = re.compile(
    r'(?=.*\b(?:ppr(?:_derive)?|garlictransfer|garlic transfer|transfer)\b)'
    r'(?=.*\b(?:delay(?:ed|s)?|stuck|slow|queue(?:d)?|wait(?:ing)?|taking forever|takes forever|not progressing|not working|issue(?:s)?)\b).*',
    re.I | re.S,
)
HELP_KEYWORDS_RE = re.compile(
    r'\b(help|issue|error|problem|bug|broken|not working|doesn.?t work|can.?t|crash|stuck|fix|how do i|how to)\b',
    re.I,
)
REDIRECT_COOLDOWN_PER_USER = 300  # only remind same user once per 5 min
_redirect_last = {}  # user_id -> timestamp



async def gemini_call(prompt, system_prompt=None, model=GEMINI_MODEL):
    try:
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            log.warning("GEMINI_API_KEY is not set")
            return None
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 8192,
                "topP": 0.95,
                "thinkingConfig": {"thinkingBudget": 1024},
            },
        }
        if system_prompt:
            body["system_instruction"] = {"parts": [{"text": system_prompt}]}
        async with aiohttp.ClientSession() as session:
            async with session.post(
                GEMINI_URL.format(model),
                headers={"X-goog-api-key": key, "Content-Type": "application/json"},
                json=body,
                timeout=aiohttp.ClientTimeout(total=90),
            ) as response:
                data = await response.json()
        if data.get("error"):
            log.warning("gemini err: %s", data["error"].get("message", "API error")[:300])
            return None
        candidates = data.get("candidates") or []
        if not candidates:
            log.warning("gemini empty response")
            return None
        parts = candidates[0].get("content", {}).get("parts", [])
        return "".join(part.get("text", "") for part in parts).strip() or None
    except asyncio.TimeoutError:
        log.warning("gemini timeout")
        return None
    except Exception as e:
        log.warning("gemini err: %s", e)
        return None


def _ollama_context(prompt, context):
    if len(context) <= OLLAMA_CONTEXT_LIMIT:
        return context
    header, *sections = context.split("\n\n## ")
    terms = {
        term.lower() for term in re.findall(r"[a-zA-Z0-9_./-]{4,}", prompt)
        if len(term) >= 4 and term.lower() not in {"this", "that", "with", "from", "what", "when", "where", "which", "does", "have", "your", "save", "file", "error", "help", "please", "work", "working"}
    }
    candidates = []
    for section in sections:
        lowered = section.lower()
        score = sum(1 for term in terms if term in lowered)
        if score:
            candidates.append((score, section))
    candidates.sort(key=lambda item: item[0], reverse=True)
    selected = []
    size = 0
    for _, section in candidates:
        if size + len(section) > OLLAMA_CONTEXT_LIMIT:
            continue
        selected.append(section)
        size += len(section)
    if not selected:
        return context[:OLLAMA_CONTEXT_LIMIT]
    return header + "\n\n## " + "\n\n## ".join(selected)


async def ollama_call(prompt, system_prompt=None):
    context = _ollama_context(prompt, system_prompt or "")
    context += "\n\nLocal fallback: answer from the supplied source when possible. If the answer is not clearly supported, say you are unsure instead of guessing."
    body = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "think": False,
        "messages": [
            {"role": "system", "content": context},
            {"role": "user", "content": prompt},
        ],
        "options": {"temperature": 0.1},
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(OLLAMA_URL, json=body, timeout=aiohttp.ClientTimeout(total=90)) as response:
                data = await response.json()
        return data.get("message", {}).get("content", "").strip() or None
    except asyncio.TimeoutError:
        log.warning("ollama timeout")
        return None
    except Exception as e:
        log.warning("ollama err: %s", e)
        return None


def _utf8_truncate(text, limit):
    return text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")


async def kimi_cli_call(prompt, system_prompt=None):
    try:
        context = _utf8_truncate(system_prompt, 90_000) if system_prompt else ""
        prompt = _utf8_truncate(prompt, 24_000)
        full_prompt = (
            "Answer with text only. Do not use tools or read/write files. "
            "Use the supplied support context and say when something is unresolved.\n\n"
            + context + "\n\nUser request:\n" + prompt
        )
        proc = await asyncio.create_subprocess_exec(
            KIMI_BIN, "-m", KIMI_MODEL, "-p", full_prompt,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd="/tmp",
        )
        out, err = await asyncio.wait_for(proc.communicate(), timeout=120)
        if proc.returncode != 0:
            log.warning("kimi exit=%d: %s", proc.returncode, err.decode(errors="replace")[-500:])
            return None
        lines = []
        for line in out.decode(errors="replace").splitlines():
            if line.startswith("kimi version ") or line.startswith("To resume this session:"):
                continue
            if line.startswith("• "):
                lines.append(line[2:].strip())
            elif line.strip():
                lines.append(line.strip())
        return "\n".join(lines).strip() or None
    except asyncio.TimeoutError:
        log.warning("kimi timeout")
        return None
    except Exception as e:
        log.warning("kimi err: %s", e)
        return None


async def claude_cli_call(prompt, system_prompt=None, image_paths=None):
    try:
        cmd = [CLAUDE_BIN, "-p", "--model", CLAUDE_MODEL]
        if system_prompt:
            cmd.extend(["--system-prompt", system_prompt])
        if image_paths:
            cmd.extend(["--allowedTools", "Read", "--permission-mode", "bypassPermissions"])
            img_lines = "\n".join(f"Read the image at {p}" for p in image_paths)
            prompt = f"{img_lines}\n\n{prompt}"
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            cwd="/tmp",
        )
        out, _ = await asyncio.wait_for(proc.communicate(prompt.encode()), timeout=90)
        if proc.returncode != 0:
            log.warning("claude exit=%d", proc.returncode)
            return None
        return out.decode(errors="replace").strip() or None
    except asyncio.TimeoutError:
        log.warning("claude timeout")
        return None
    except Exception as e:
        log.warning("claude err: %s", e)
        return None


async def claude_call(prompt, system_prompt=None, image_paths=None, allow_ollama=True, allow_kimi=True):
    cli_context = system_prompt[:120_000] if system_prompt else None
    if not image_paths:
        result = await claude_cli_call(prompt, cli_context)
        if result:
            return result
        result = await gemini_call(prompt, system_prompt)
        if result:
            return result
        result = await gemini_call(prompt, system_prompt, GEMINI_FALLBACK_MODEL)
        if result:
            return result
        if allow_ollama:
            return await ollama_call(prompt, system_prompt)
        return None
    return await claude_cli_call(prompt, cli_context, image_paths)


async def claude_check(text):
    prompt = PROMPT + text
    raw = await claude_call(prompt, allow_ollama=False)
    if not raw:
        return {"flag": False, "reason": "err: no response", "_thinking": ""}
    # Claude may wrap JSON in markdown fences
    cleaned = re.sub(r'^```(?:json)?\s*', '', raw, flags=re.M)
    cleaned = re.sub(r'```\s*$', '', cleaned, flags=re.M).strip()
    # Extract thinking if Claude included it before the JSON
    thinking = ""
    try:
        # Find the JSON object in the output
        json_match = re.search(r'\{[^{}]*"flag"[^{}]*\}', cleaned)
        if json_match:
            thinking = cleaned[:json_match.start()].strip()
            verdict = json.loads(json_match.group())
        else:
            verdict = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError) as e:
        log.warning("claude JSON parse err: %s | raw: %s", e, raw[:200])
        return {"flag": False, "reason": f"parse err", "_thinking": raw[:500]}
    verdict["_thinking"] = thinking
    return verdict


def get_log_channel(guild):
    for ch in guild.text_channels:
        if ch.name == LOG_CHANNEL_NAME:
            return ch
    return None


@bot.event
async def on_ready():
    log.info("logged in as %s (id %s)", bot.user, bot.user.id)
    if not stale_ticket_cleanup.is_running():
        stale_ticket_cleanup.start()


@bot.event
async def on_member_join(member):
    try:
        channel = bot.get_channel(WELCOME_CHANNEL_ID)
        if channel is None:
            channel = await bot.fetch_channel(WELCOME_CHANNEL_ID)
        await channel.send(
            f"Welcome {member.mention} to GarlicSaves! You're member #{member.guild.member_count}. "
            "Grab the latest tools and updates in #announcements."
        )
        log.info("welcomed %s (id %s) to the server", member.display_name, member.id)
    except Exception as e:
        log.warning("failed to welcome %s (id %s): %s", member.display_name, member.id, e)


async def maybe_react(message, text):
    global last_react_time
    try:
        raw = await claude_call(REACT_PROMPT + text)
        if not raw:
            return
        emoji = raw.strip()
        if not emoji or "skip" in emoji.lower() or len(emoji) > 4:
            return
        await message.add_reaction(emoji)
        last_react_time = time.time()
        log.info("  reacted %s to %s in #%s", emoji, message.author.display_name, message.channel.name)
    except Exception as e:
        log.debug("react failed: %s", e)


MODLOG_PROMPT = """You are garlicbot, the moderator for a PS4/PS5 save tools Discord server (garlicsaves.com). You're being asked a question by a server admin in the mod-log channel. Answer concisely and helpfully. You can explain your moderation decisions, discuss server rules, or chat about anything related to the server.

If the admin is asking about a specific moderation action, explain your reasoning clearly. If they're asking you to do something you can't (like unban someone), say so.
If an admin asks you to communicate with another user (e.g. "ask @user ...", "tell @user ..."), craft your response ADDRESSED TO THAT USER. Include the <@userid> mention. If asked to write in another language, write in that language. You CAN post in other channels — just write the message.

Discord mentions look like <@123456789> for users. Keep them exactly as-is. Do NOT say you can't post in other channels — you can.

Keep responses short — 1-3 sentences unless more detail is needed. Be direct, not corporate.

"""

HISTORY_PROMPT = """You are garlicbot, a helpful bot in a PS4/PS5 save tools Discord server (garlicsaves.com). Someone just asked you a question. You've been given recent message history from the channel to help you answer.

Your job:
- If they're asking whether someone else had a similar issue, search the history for relevant messages and summarize what was said and any solutions found
- If they're asking a general question about PS4/PS5 saves, homebrew, jailbreaking, or the tools, answer from what you know
- If the history has relevant info, reference it naturally ("yeah someone mentioned X earlier", "looks like [user] had the same thing and fixed it by...")
- If you don't find anything relevant in the history, just say so honestly — don't make stuff up
- If an admin asks you to communicate with another user (e.g. "ask @user ...", "tell @user ..."), craft your response ADDRESSED TO THAT USER, not to the admin. Include the <@userid> mention so they get notified. If asked to write in another language, write in that language. Include the technical details the admin gave you, rephrased naturally. You CAN post in other channels — the bot handles delivery. Just write the message.
- If asked to post in a specific channel (e.g. "in #general"), just write the message content. The bot will send it to the right channel.

Discord mentions look like <@123456789> for users and <#123456789> for channels. Keep user mentions exactly as-is in your response — Discord renders them. Do NOT say you can't post in other channels — you can.

Keep it casual and helpful. 1-3 sentences unless the answer needs more. Don't be corporate.

For basic Windows installation help, lead with the prebuilt Windows installer from the current GitHub release, not source-build commands. Use the troubleshooting guidance in the knowledge base for A0 metadata timeouts, 14.23 disconnects, firewall/oracle failures, and missing-save errors. Do not recommend disabling the firewall permanently or deleting a save without first making a backup.

"""

# Rate limit public @mentions so people can't spam the LLM
_mention_cooldowns = {}
MENTION_COOLDOWN = 30  # seconds per user


IMAGE_CONTENT_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10 MB


async def _download_attachments(message):
    """Download image attachments to temp files, return list of paths."""
    import tempfile, aiohttp
    paths = []
    for att in message.attachments:
        if att.content_type and att.content_type.split(";")[0].strip() in IMAGE_CONTENT_TYPES and att.size <= MAX_IMAGE_SIZE:
            ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}.get(att.content_type.split(";")[0].strip(), ".png")
            try:
                fd, path = tempfile.mkstemp(suffix=ext, prefix="discord_img_")
                os.close(fd)
                await att.save(path)
                paths.append(path)
                log.info("  saved attachment %s (%d bytes) to %s", att.filename, att.size, path)
            except Exception as e:
                log.warning("  attachment download failed: %s", e)
            if len(paths) >= 4:
                break
    return paths


SUMMARY_RE = re.compile(r'\b(summar|recap|report|issues?\s+reported|what.+reported|digest)\b', re.I)
SUMMARY_CHANNELS = ["issues-and-help", "testing", "general", "saves"]

LATEST_RELEASE_RE = re.compile(
    r'\b(?:latest|newest|current)\b[\w\s]{0,30}\b(?:version|release|garlictransfer|garlic transfer)\b'
    r'|\b(?:download|install|update|upgrade)\b[\w\s]{0,40}\b(?:garlictransfer|garlic transfer|installer|exe|dmg|appimage)\b'
    r'|\b(?:garlictransfer|garlic transfer)\b[\w\s]{0,40}\b(?:download|install|update|upgrade|latest|newest)\b',
    re.I,
)


def _latest_release_requested(text):
    if re.search(r'\bfirmware\b', text, re.I) and not re.search(r'garlictransfer|garlic transfer', text, re.I):
        return False
    if re.search(r'\bsaves?\b', text, re.I) and re.search(r'\bdownload\b', text, re.I) and not re.search(r'\b(?:latest|newest|current)\b', text, re.I):
        return False
    return bool(LATEST_RELEASE_RE.search(text))


async def _fetch_channel_today(channel, cutoff):
    lines = []
    try:
        async for msg in channel.history(limit=300, after=cutoff, oldest_first=True):
            if msg.author.bot:
                continue
            body = msg.content[:250] if msg.content else ""
            if not body:
                continue
            lines.append(f"{msg.author.display_name}: {body}")
    except Exception:
        pass
    return lines


def _message_chunks(text, limit=1900):
    remaining = text.strip()
    while len(remaining) > limit:
        split_at = max(remaining.rfind("\n", 0, limit), remaining.rfind(" ", 0, limit))
        if split_at < limit // 2:
            split_at = limit
        chunk = remaining[:split_at].rstrip()
        if chunk:
            yield chunk
        remaining = remaining[split_at:].lstrip()
    if remaining:
        yield remaining


async def chat_reply(message, text, is_modlog=False):
    """Generate a conversational reply."""
    context_lines = []
    history_limit = 15 if is_modlog else 100

    try:
        async for msg in message.channel.history(limit=history_limit, before=message):
            if msg.embeds and is_modlog:
                e = msg.embeds[0]
                context_lines.append(f"[{e.title}] {' | '.join(f.value for f in e.fields if f.value)}")
            elif msg.content:
                author = "garlicbot" if msg.author.id == bot.user.id else f"{msg.author.display_name} (<@{msg.author.id}>)"
                context_lines.append(f"{author}: {msg.content[:200]}")
    except Exception:
        pass

    if is_modlog and SUMMARY_RE.search(text) and message.guild:
        cutoff = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        cross_sections = []
        for ch_name in SUMMARY_CHANNELS:
            ch = discord.utils.get(message.guild.text_channels, name=ch_name)
            if not ch:
                continue
            lines = await _fetch_channel_today(ch, cutoff)
            if lines:
                cross_sections.append(f"--- #{ch_name} (today, {len(lines)} messages) ---\n" + "\n".join(lines))
        if cross_sections:
            context_lines.insert(0, "CROSS-CHANNEL MESSAGES FROM TODAY:\n" + "\n\n".join(cross_sections) + "\n--- end cross-channel ---")

    context = ""
    if context_lines:
        context_lines.reverse()
        context = "Channel history (oldest first):\n" + "\n".join(context_lines) + "\n\n"

    image_paths = await _download_attachments(message)

    base_prompt = MODLOG_PROMPT if is_modlog else HISTORY_PROMPT
    if image_paths:
        base_prompt += "The user attached screenshot(s). Examine them and factor what you see into your answer.\n\n"
    prompt = base_prompt + context + f"{message.author.display_name} (<@{message.author.id}>): {text}\n\ngarlicbot:"
    sys_prompt = None if is_modlog else _load_knowledge()
    if not is_modlog and (message.channel.name == HELP_CHANNEL or HELP_KEYWORDS_RE.search(text)):
        sys_prompt = (sys_prompt or "") + "\n\n" + _load_source_context()
    other_mentions = [u for u in message.mentions if u.id != bot.user.id]
    # Detect target channel: proper #mention, or fallback to "in #name" / "in name" text
    target_channel = None
    is_admin = isinstance(message.author, discord.Member) and (
        message.author.guild_permissions.administrator or message.author.guild_permissions.manage_messages)
    if is_admin:
        if message.channel_mentions:
            target_channel = message.channel_mentions[0]
        elif message.guild:
            # Strip zero-width chars and try to match "in #channel" or "in channel"
            clean_text = re.sub(r'[​‌‍﻿]', '', text)
            ch_match = re.search(r'\bin\s+#?(\w[\w-]*)', clean_text, re.I)
            if ch_match:
                ch_name = ch_match.group(1).lower()
                target_channel = discord.utils.get(message.guild.text_channels, name=ch_name)
    # Treat as outbound if there's a target channel, other user mentions, or admin
    # used words like "ask", "tell" with a name (even without a proper @mention)
    is_outbound = bool(target_channel) or bool(other_mentions)
    if not is_outbound and is_admin:
        is_outbound = bool(re.search(r'\b(ask|tell|message|say to|let .+ know)\b', text, re.I))
    try:
        reply = await claude_call(prompt, system_prompt=sys_prompt or None, image_paths=image_paths or None)
        if reply:
            # Strip any leaked XML/tool-use markup from Claude CLI
            reply = re.sub(r'</?(?:result|antml:[a-z_]+|function_calls?|invoke)[^>]*>', '', reply).strip()
            dest = target_channel or message.channel
            chunks = list(_message_chunks(reply))
            if is_outbound:
                for chunk in chunks:
                    await dest.send(chunk)
                if target_channel and target_channel.id != message.channel.id:
                    await message.reply(f"Sent in {target_channel.mention}")
            elif chunks:
                await message.reply(chunks[0])
                for chunk in chunks[1:]:
                    await message.channel.send(chunk)
            log.info("  chat reply in #%s to %s (dest=#%s)", message.channel.name,
                     message.author.display_name, dest.name)
    except Exception as e:
        log.warning("chat reply failed: %s", e)
    finally:
        for p in image_paths:
            try:
                os.unlink(p)
            except OSError:
                pass


async def status_reply(message, ppr_delay=False):
    started = time.monotonic()
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(STATUS_URL, timeout=aiohttp.ClientTimeout(total=15)) as response:
                await response.read()
                elapsed = time.monotonic() - started
                if response.status == 200:
                    stats = await response.json()
                    rates = stats.get("stats") or {}
                    free_queue = stats.get("free_queued", stats.get("queued", 0))
                    priority_queue = stats.get("priority_queued", 0)
                    workers = stats.get("workers_online", 0)
                    users_online = stats.get("online_now", 0)
                    save_rate = rates.get("save_submissions_per_min", 0)
                    ppr_rate = rates.get("ppr_submissions_per_min", 0)
                    completed_rate = rates.get("spm", 0)
                    if ppr_delay:
                        assessment = (
                            "Delayed PPR is usually queue congestion, not a broken save or transfer. "
                            f"There are {workers} workers serving {users_online} users online, with PPR requests arriving at {ppr_rate}/min. "
                            "The workers cannot keep up, so free PPR jobs wait for available capacity. "
                            "Do not keep resubmitting; it adds more load and does not move you ahead. Priority is typically faster."
                        )
                    elif free_queue >= 100:
                        assessment = (
                            "The free queue is very high, so free jobs may be delayed. "
                            "Priority is typically faster."
                        )
                    elif workers == 0:
                        assessment = "No volunteer workers are online right now. Priority is typically faster."
                    else:
                        assessment = "Free jobs are processing. Priority is typically faster."
                    await message.reply(
                        f"GarlicSaves is **online** — stats returned HTTP 200 in **{elapsed:.2f}s**.\n"
                        f"**Free queue:** {free_queue} | **Priority queue:** {priority_queue}\n"
                        f"**Workers online:** {workers} | **Users online:** {users_online}\n"
                        f"**Save submissions/min:** {save_rate} | **PPR submissions/min:** {ppr_rate} | **Completed saves/min:** {completed_rate}\n"
                        f"{assessment} {STATUS_URL}"
                    )
                else:
                    await message.reply(
                        f"GarlicSaves may be having issues — stats returned HTTP {response.status} "
                        f"in **{elapsed:.2f}s**. {STATUS_URL}"
                    )
    except (asyncio.TimeoutError, aiohttp.ClientError):
        elapsed = time.monotonic() - started
        await message.reply(
            f"I couldn't reach GarlicSaves stats in **{elapsed:.2f}s**. "
            f"The site may be down or unreachable. {STATUS_URL}"
        )


async def error_code_reply(message, code_q, full_text):
    """Look up an error code and reply with results."""
    normalized_code = code_q.upper()
    if normalized_code == "NW-102254-4":
        await message.reply(
            "**NW-102254-4** usually means the GarlicSaves server is backed up. "
            "Free PPR jobs can wait when workers cannot keep up. **Priority queue usually avoids this delay**: "
            "<https://garlicsaves.com/donate/priority>\n"
            "Live queue status: <https://garlicsaves.com/api/v1/stats>"
        )
        return
    if normalized_code.startswith("NW-"):
        await message.reply(
            f"**{normalized_code}** is typically a network connection issue. "
            "On Windows, set your network to **Private**, allow GarlicTransfer through the firewall on **Private networks**, "
            "and make sure the PC and PS5 are on the same normal home network. Avoid guest Wi-Fi, VPNs, hotspots, "
            "and AP/client isolation. Also enable Network discovery and File and printer sharing."
        )
        return
    results = lookup_error(code_q)
    if not results:
        await message.reply(f"No results for `{code_q}`. Try the full lookup at <https://garlicsaves.com/tools/error-lookup?q={code_q}>")
        return

    lines = []
    for r in results:
        platform = r.get("platform", "?").upper()
        code = r.get("code", "—")
        hex_ = r.get("hex", "—")
        sce = r.get("sce", "—")
        desc = r.get("desc", "No description")
        lines.append(f"**[{platform}] {code}** (`{hex_}`)\n`{sce}`\n{desc}")

    header = f"Found {len(results)} result{'s' if len(results) != 1 else ''} for `{code_q}`:"
    body = "\n\n".join(lines)
    footer = f"\nFull database: <https://garlicsaves.com/tools/error-lookup?q={code_q}>"
    reply = f"{header}\n\n{body}\n{footer}"
    await message.reply(reply[:2000])
    log.info("  error lookup for %s -> %d results in #%s", code_q, len(results), message.channel.name)


TICKET_STATE_FILE = os.path.expanduser("~/.garlic_ticket_state.json")
TICKET_LOCK = asyncio.Lock()
TICKET_PROMPT = """Thanks for opening a ticket! What do you need help with?
1. Waiting for PPR / the free queue
2. GarlicTransfer or a network error
3. Decrypt, encrypt or resign error
4. Account or Priority problem
5. Something else

Reply with a number or a category name. Type `!close` to close this thread."""
TICKET_CATEGORIES = {
    "1": "queue-info",
    "2": "network",
    "3": "save-error",
    "4": "account",
    "5": "other",
}
TICKET_CATEGORY_ALIASES = {
    "queue": "1",
    "ppr": "1",
    "ppr_derive": "1",
    "waiting": "1",
    "network": "2",
    "transfer": "2",
    "garlictransfer": "2",
    "save": "3",
    "decrypt": "3",
    "encrypt": "3",
    "resign": "3",
    "account": "4",
    "priority": "4",
    "other": "5",
}


def _load_ticket_state():
    try:
        with open(TICKET_STATE_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_ticket_state(state):
    temporary = TICKET_STATE_FILE + ".tmp"
    with open(temporary, "w") as f:
        json.dump(state, f, indent=2)
    os.replace(temporary, TICKET_STATE_FILE)


def _ticket_category(text):
    normalized = re.sub(r"[^a-z0-9_]+", " ", text.lower()).strip()
    if normalized in TICKET_CATEGORIES:
        return normalized
    for alias, number in TICKET_CATEGORY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", normalized):
            return number
    return None


def _ticket_details_prompt(category):
    if category == "network":
        return (
            "Please send the exact error code/text, GarlicTransfer version and PS5 firmware, "
            "what you were doing, and any log or screenshot. Also confirm whether Windows is set "
            "to a Private network and GarlicTransfer is allowed through the firewall."
        )
    if category == "save-error":
        return (
            "Please send the operation (decrypt, encrypt or resign), exact error, job ID if available, "
            "and any log or screenshot. Include whether the job failed or is only waiting."
        )
    if category == "account":
        return (
            "Please send your GarlicSaves username, what account or Priority issue you are seeing, "
            "and the relevant time or payment status if you have it. Do not send your password."
        )
    return "Please describe the issue in detail, including the exact error and any log or screenshot."


async def _handle_ticket_message(message):
    if message.channel.name != HELP_CHANNEL:
        return False
    member = message.author
    if isinstance(member, discord.Member) and len(member.roles) > 1:
        return False
    async with TICKET_LOCK:
        state = _load_ticket_state()
        existing_id = state.get(str(member.id), {}).get("thread_id")
        if existing_id:
            existing = message.guild.get_thread(int(existing_id))
            if existing and not existing.archived and not existing.locked:
                await message.reply(f"You already have an open ticket: {existing.mention}")
                return True
            state.pop(str(member.id), None)
        username = re.sub(r"[^a-z0-9-]+", "-", member.display_name.lower()).strip("-") or "user"
        thread = await message.create_thread(
            name=f"triage-{username}-{str(message.id)[-4:]}",
            auto_archive_duration=1440,
            reason=f"Support ticket for {member.display_name}",
        )
        state[str(member.id)] = {
            "thread_id": str(thread.id),
            "created_at": message.created_at.isoformat(),
            "category": "awaiting",
            "step": "category",
        }
        _save_ticket_state(state)
        await thread.send(f"{member.mention} {TICKET_PROMPT}")
        await message.reply(f"Ticket created: {thread.mention}")
        log.info("created ticket %s for %s", thread.name, member.display_name)
        return True


async def _ticket_flow_message(message):
    if not getattr(message.channel, "name", None):
        return False
    state = _load_ticket_state()
    owner_id, item = next(
        ((uid, data) for uid, data in state.items() if data.get("thread_id") == str(message.channel.id)),
        (None, None),
    )
    if not item or item.get("step", "complete") == "complete":
        return False
    text = message.content.strip()
    if item.get("step") == "details":
        item["step"] = "complete"
        _save_ticket_state(state)
        await message.channel.send(
            f"**Triage complete:** {item['category']}\n"
            f"**User:** {message.author.display_name}\n"
            f"**Details:** {text[:1500]}\n\n"
            "Staff can review this ticket when available. Type `!close` when resolved."
        )
        return True

    category = _ticket_category(text)
    if not category:
        await message.reply(TICKET_PROMPT)
        return True
    category_name = TICKET_CATEGORIES[category]
    username = re.sub(r"^triage-|^ticket-", "", message.channel.name)
    item["category"] = category_name
    item["step"] = "complete" if category_name == "queue-info" else "details"
    _save_ticket_state(state)
    prefix = category_name if category_name == "queue-info" else f"ticket-{category_name}"
    await message.channel.edit(name=f"{prefix}-{username}")
    if category_name == "queue-info":
        await status_reply(message, ppr_delay=True)
        await message.channel.send(
            "This thread is marked **queue-info**, not a staff ticket. "
            "If you have an actual error code, post it for more help; otherwise type `!close`."
        )
    else:
        await message.channel.send(_ticket_details_prompt(category_name))
    return True


async def _handle_ticket_close(message):
    if not isinstance(message.channel, discord.Thread) or not message.content.lower().startswith("!close"):
        return False
    state = _load_ticket_state()
    owner_id = next((uid for uid, item in state.items() if item.get("thread_id") == str(message.channel.id)), None)
    if not owner_id:
        return False
    is_owner = message.author.id == int(owner_id)
    is_staff = isinstance(message.author, discord.Member) and (
        message.author.guild_permissions.administrator or message.author.guild_permissions.manage_messages)
    if not is_owner and not is_staff:
        await message.reply("Only the ticket owner or staff can close this ticket.")
        return True
    await message.channel.send("Closing this ticket. Thanks!")
    state.pop(owner_id, None)
    _save_ticket_state(state)
    await message.channel.edit(locked=True, archived=True, reason=f"Ticket closed by {message.author.display_name}")
    log.info("closed ticket %s by %s", message.channel.name, message.author.display_name)
    return True


def _ticket_activity(thread):
    return discord.utils.snowflake_time(thread.last_message_id or thread.id)


def _is_ticket(thread):
    return thread.name.startswith(("triage-", "ticket-", "queue-info-"))


async def _ticket_threads(help_channel):
    threads = {thread.id: thread for thread in help_channel.threads if _is_ticket(thread)}
    async for thread in help_channel.archived_threads(limit=None):
        if _is_ticket(thread):
            threads[thread.id] = thread
    return threads.values()


async def purge_stale_tickets():
    archived_count = 0
    removed_ids = set()
    for guild in bot.guilds:
        help_channel = next((channel for channel in guild.text_channels if channel.name == HELP_CHANNEL), None)
        if help_channel is None:
            continue
        now = datetime.now(timezone.utc)
        threads = await _ticket_threads(help_channel)
        stale = []
        for thread in threads:
            hours = 24 if thread.name.startswith("queue-info-") else 48
            if _ticket_activity(thread) <= now - timedelta(hours=hours):
                stale.append(thread)
        log.info("ticket cleanup found %d stale ticket(s) in %s", len(stale), guild.name)
        for thread in stale:
            try:
                await thread.edit(
                    locked=True,
                    archived=True,
                    reason=f"Ticket archived after inactivity ({'24' if thread.name.startswith('queue-info-') else '48'} hours)",
                )
                archived_count += 1
                removed_ids.add(str(thread.id))
                log.info("archived stale ticket %s (%s)", thread.name, thread.id)
            except discord.NotFound:
                removed_ids.add(str(thread.id))
            except discord.HTTPException as exc:
                log.warning("failed to archive stale ticket %s (%s): %s", thread.name, thread.id, exc)
            await asyncio.sleep(0.1)
    if removed_ids:
        async with TICKET_LOCK:
            state = _load_ticket_state()
            changed = False
            for user_id, item in list(state.items()):
                if item.get("thread_id") in removed_ids:
                    state.pop(user_id, None)
                    changed = True
            if changed:
                _save_ticket_state(state)
    return archived_count


@tasks.loop(hours=1)
async def stale_ticket_cleanup():
    try:
        await purge_stale_tickets()
    except Exception:
        log.exception("stale ticket cleanup failed")


@stale_ticket_cleanup.before_loop
async def before_stale_ticket_cleanup():
    await bot.wait_until_ready()


@bot.event
async def on_message(message):
    if message.author.bot:
        return
    if not message.guild:
        await handle_gt_mention(message, bot.user, gt_diagnostics)
        return
    if getattr(message.channel, 'parent_id', None) == MODDED_OUTFITS_CHANNEL_ID and message.id == message.channel.id:
        has_image = any(
            (attachment.content_type or "").startswith("image/")
            or attachment.filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))
            for attachment in message.attachments
        )
        if not has_image:
            try:
                await message.author.send(
                    "Your modded-outfits post was removed because a screenshot is required. "
                    "Please create the post again with an image attached."
                )
            except discord.HTTPException:
                pass
            await message.channel.delete()
            return
    if not message.content:
        return

    text = message.content
    member = message.author

    if await _handle_ticket_close(message):
        return
    if await handle_gt_mention(message, bot.user, gt_diagnostics):
        return
    if await _ticket_flow_message(message):
        return
    if await _handle_ticket_message(message):
        return


    log.info("msg in #%s from %s: %s", message.channel.name, member.display_name, text[:80])

    if PRIORITY_QUESTION_RE.search(text):
        await message.reply(
            "Get Priority Queue here: <https://garlicsaves.com/donate/priority> — "
            "it reduces queue wait time, but does not fix network or save errors."
        )
        return

    if STATUS_QUESTION_RE.search(text):
        await status_reply(message)
        return

    if PPR_DELAY_RE.search(text):
        await status_reply(message, ppr_delay=True)
        return

    if re.search(r'\binvalid\s+api\b', text, re.I):
        await message.reply(
            "Global API key has been revoked. Update to the latest version: "
            "<https://github.com/earthonion/GarlicTransfer/releases/latest>"
        )
        return

    if re.search(r'private mode|network setup|network discovery|can.?t find (?:my |the )?ps5|ps5 not found|discovery failed', text, re.I):
        await message.reply(
            "**Windows network setup for GarlicTransfer**\n"
            "1. **Settings > Network & internet > Wi-Fi**, select your network, and choose **Private network**.\n"
            "2. **Control Panel > Network and Sharing Center > Change advanced sharing settings**: under **Private**, enable **Network discovery** and **File and printer sharing**.\n"
            "3. **Windows Security > Firewall & network protection**: confirm the active network is Private, then use **Allow an app through firewall** and enable GarlicTransfer on **Private networks**. Do not disable the firewall.\n"
            "4. Connect the PC and PS5 to the same normal home router. Avoid guest Wi-Fi, VPNs, hotspots, and AP/client isolation. Ethernet for the PS5 is preferred.\n"
            "5. Run `ipconfig` on Windows to find your PC IPv4 address. On the PS5, use **Settings > Network > View Connection Status** to find its IP, then run `ping PS5_IP_ADDRESS` from Windows.\n"
            "6. In GarlicTransfer, use **Discover Consoles** or **Manual Connect** with the PS5 IPv4 address. Restart the app and router if discovery previously worked."
        )
        return

    # Respond to @mentions (user or role) or replies to the bot in any channel
    bot_role_id = None
    if message.guild and message.guild.me:
        for r in message.guild.me.roles:
            if r.managed and r.name.lower() == "garlicbot":
                bot_role_id = r.id
                break
    mentioned = bot.user in message.mentions
    role_mentioned = bot_role_id and bot_role_id in [r.id for r in message.role_mentions]
    is_reply_to_bot = (message.reference and message.reference.resolved
                       and hasattr(message.reference.resolved, 'author')
                       and message.reference.resolved.author.id == bot.user.id)
    if mentioned or role_mentioned or is_reply_to_bot:
        clean = text.replace(f"<@{bot.user.id}>", "").replace(f"<@&{bot_role_id}>", "").strip() if bot_role_id else text.replace(f"<@{bot.user.id}>", "").strip()
        if not clean:
            return
        is_modlog = message.channel.name == LOG_CHANNEL_NAME
        # Per-user cooldown in public channels
        if not is_modlog:
            uid = member.id
            now = time.time()
            if uid in _mention_cooldowns and now - _mention_cooldowns[uid] < MENTION_COOLDOWN:
                return
            _mention_cooldowns[uid] = now
        if _latest_release_requested(clean):
            await message.reply(
                "Download the latest GarlicTransfer release for Windows, macOS, or Linux: "
                "<https://github.com/earthonion/GarlicTransfer/releases/latest>"
            )
            return
        # Check if they're asking about an error code
        # First check their own message for an error code
        error_match = ERROR_CODE_RE.search(clean)
        search_text = clean
        # If no code in their message, check the message they're replying to
        if not error_match and message.reference and message.reference.resolved:
            ref_content = getattr(message.reference.resolved, 'content', '') or ''
            error_match = ERROR_CODE_RE.search(ref_content)
            if error_match:
                search_text = ref_content
        # Still nothing? Check the previous message in the channel
        if not error_match and any(w in clean.lower() for w in ("error", "code", "what is", "what's")):
            try:
                prev = [m async for m in message.channel.history(limit=5, before=message) if not m.author.bot and m.content]
                for prev_msg in prev:
                    error_match = ERROR_CODE_RE.search(prev_msg.content)
                    if error_match:
                        search_text = prev_msg.content
                        break
            except Exception:
                pass
        if error_match:
            code_q = error_match.group(1) or error_match.group(2) or error_match.group(3)
            asyncio.create_task(error_code_reply(message, code_q, search_text))
        else:
            asyncio.create_task(chat_reply(message, clean, is_modlog=is_modlog))
        return

    has_roles = isinstance(member, discord.Member) and len(member.roles) > 1

    # Don't moderate members with any role above @everyone, or admins/mods
    if has_roles:
        return
    if isinstance(member, discord.Member):
        if member.guild_permissions.administrator or member.guild_permissions.manage_messages:
            return

    if len(text) < 3:
        return
    if text.startswith("!"):
        return

    log.info("checking [#%s] %s: %s", message.channel.name, member.display_name, text[:100])

    verdict = await claude_check(text)
    thinking = verdict.get("_thinking", "")
    log_ch = get_log_channel(message.guild)

    if not verdict.get("flag"):
        # Log near-misses: when the LLM had reasoning about the message but decided not to flag
        if thinking and log_ch and any(w in thinking.lower() for w in ("violation", "flag", "rude", "hostile", "borderline", "considered", "close")):
            try:
                embed = discord.Embed(color=0xffaa00, title="🟡 Considered but allowed")
                embed.add_field(name="User", value=member.mention, inline=True)
                embed.add_field(name="Channel", value=f"#{message.channel.name}", inline=True)
                embed.add_field(name="Message", value=text[:1000], inline=False)
                embed.add_field(name="Thinking", value=thinking[:1000], inline=False)
                await log_ch.send(embed=embed)
            except Exception:
                pass
        # Maybe react to the message
        global last_react_time
        now = time.time()
        if now - last_react_time > REACT_COOLDOWN and random.random() < REACT_CHANCE and len(text) > 10:
            asyncio.create_task(maybe_react(message, text))
        return

    reason = verdict.get("reason", "rule violation")
    action = verdict.get("action", "delete")
    log.info("  FLAG in #%s by %s: %s | action=%s | msg: %s", message.channel.name,
             member.display_name, reason, action, text[:120])

    # Always delete the message
    try:
        await message.delete()
        log.info("  deleted message")
    except discord.Forbidden:
        log.warning("  no permission to delete")
    except Exception as e:
        log.warning("  delete failed: %s", e)

    if not isinstance(member, discord.Member):
        return

    if action == "rename":
        try:
            await member.edit(nick="reformed", reason=reason)
            log.info("  renamed %s to 'reformed'", member.display_name)
        except discord.Forbidden:
            log.warning("  no permission to rename %s", member.display_name)
        try:
            await member.send(
                f"Your nickname was changed because it violated server rules.\n"
                f"**Reason:** {reason}\n\n"
                f"If you think this was a mistake, contact a server admin."
            )
        except (discord.Forbidden, discord.HTTPException):
            pass

    elif action == "ban":
        try:
            await member.send(
                f"You have been banned from the server.\n"
                f"**Reason:** {reason}"
            )
        except (discord.Forbidden, discord.HTTPException):
            pass
        try:
            await member.ban(reason=reason, delete_message_days=1)
            log.info("  BANNED %s: %s", member.display_name, reason)
        except discord.Forbidden:
            log.warning("  no permission to ban %s", member.display_name)
        except Exception as e:
            log.warning("  ban failed: %s", e)

    elif action in MUTE_DURATIONS:
        duration = MUTE_DURATIONS[action]
        label = MUTE_LABELS[action]
        try:
            await member.timeout(duration, reason=reason)
            log.info("  muted %s for %s", member.display_name, label)
        except discord.Forbidden:
            log.warning("  no permission to timeout %s", member.display_name)
        except Exception as e:
            log.warning("  timeout failed: %s", e)
        try:
            await member.send(
                f"Your message in **#{message.channel.name}** was removed and you've been muted for **{label}**.\n"
                f"**Reason:** {reason}\n\n"
                f"If you think this was a mistake, contact a server admin."
            )
        except (discord.Forbidden, discord.HTTPException):
            pass

    else:
        # action == "delete" or unknown — already deleted above, no further punishment
        pass

    # Post to mod-log channel
    if log_ch:
        try:
            colors = {"delete": 0x3498db, "mute_5m": 0xe67e22, "mute_30m": 0xe74c3c,
                       "mute_1h": 0x992d22, "ban": 0x000000, "rename": 0x9b59b6}
            labels = {"delete": "🗑️ Deleted", "mute_5m": "🔇 Muted 5m", "mute_30m": "🔇 Muted 30m",
                      "mute_1h": "🔇 Muted 1h", "ban": "🔨 Banned", "rename": "✏️ Renamed"}
            embed = discord.Embed(color=colors.get(action, 0x95a5a6),
                                  title=labels.get(action, f"🔴 {action}"))
            embed.add_field(name="User", value=member.mention, inline=True)
            embed.add_field(name="Channel", value=f"#{message.channel.name}", inline=True)
            embed.add_field(name="Reason", value=reason, inline=False)
            embed.add_field(name="Message", value=text[:1000], inline=False)
            if thinking:
                embed.add_field(name="Thinking", value=thinking[:1000], inline=False)
            await log_ch.send(embed=embed)
        except Exception as e:
            log.warning("  mod-log post failed: %s", e)


def main():
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("DISCORD_BOT_TOKEN is required")
    bot.run(token, log_handler=None)


if __name__ == "__main__":
    main()
