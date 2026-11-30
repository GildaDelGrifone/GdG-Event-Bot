"""Event text with links: the stored form of extra_info / description (and of the text the AI parses).

The stored form is Telegram-safe HTML whose only tags are links: every character is HTML-escaped (`&amp;`, `&lt;`)
and `<a href="URL">text</a>` is kept only for http, https and tg URLs. `sanitize_rich_text` produces it from any
input (a Telegram message, the AI output, an edit, an old plain-text row) and is idempotent, so the renderers call it
again on every value. `to_plain` gives the visible text where links make no sense (story, Eventbrite summary, logs).
"""
import html
import re

ALLOWED_SCHEMES = ("http://", "https://", "tg://")
LINK_ENTITY_TYPES = ("text_link", "text_mention")

_LINK_RE = re.compile(r"""<a\s+href\s*=\s*(?:"([^"<>]*)"|'([^'<>]*)')\s*>(.*?)</a\s*>""", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^<>]*>")
_TOKEN_RE = re.compile(r"<[^<>]*>|&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);|.", re.DOTALL)
_TAG_NAME_RE = re.compile(r"</?\s*([a-zA-Z][\w-]*)")
_COMMAND_RE = re.compile(r"^\s*/\S+\s*")


def _escape_text(segment):
    return html.escape(html.unescape(segment), quote=False)


def _safe_url(raw_url):
    url = html.unescape(raw_url or "").strip()
    return url if url.lower().startswith(ALLOWED_SCHEMES) and len(url) > 6 else None


def _link(url, text):
    text = " ".join(text.split())
    return f'<a href="{html.escape(url, quote=True)}">{html.escape(text, quote=False)}</a>'


def sanitize_rich_text(value):
    """Escaped text plus well-formed http(s)/tg links; anything else (other tags, bad links) shows literally."""
    if not value:
        return ""
    value = str(value)
    out, last = [], 0
    for match in _LINK_RE.finditer(value):
        url = _safe_url(match.group(1) if match.group(1) is not None else match.group(2))
        inner = html.unescape(match.group(3))
        if url is None or not inner.strip() or "<" in inner:
            continue  # left in the text, escaped below
        out.append(_escape_text(value[last:match.start()]))
        out.append(_link(url, inner))
        last = match.end()
    out.append(_escape_text(value[last:]))
    return "".join(out)


def to_plain(value):
    """Visible text of a rich value: links become their text, entities are decoded."""
    text = _LINK_RE.sub(lambda m: m.group(3), sanitize_rich_text(value))
    return html.unescape(text)


def _utf16_len(text):
    return len(text.encode("utf-16-le")) // 2


def visible_length(html_text):
    """Length of Telegram HTML as Telegram counts it: tags excluded, entities decoded, UTF-16 code units."""
    return _utf16_len(html.unescape(_TAG_RE.sub("", html_text or "")))


def truncate_html(html_text, limit, ellipsis="..."):
    """Cuts Telegram HTML to `limit` visible UTF-16 units (ellipsis included), never inside a tag or an entity, and
    closes the tags left open."""
    if visible_length(html_text) <= limit:
        return html_text
    budget = max(0, limit - _utf16_len(ellipsis))
    out, open_tags, used = [], [], 0
    for token in _TOKEN_RE.findall(html_text):
        if token.startswith("<") and token.endswith(">") and len(token) > 1:
            name = _TAG_NAME_RE.match(token)
            if not name:
                continue
            tag = name.group(1).lower()
            if token.startswith("</"):
                if tag in open_tags:
                    while open_tags:
                        closed = open_tags.pop()
                        out.append(f"</{closed}>")
                        if closed == tag:
                            break
            elif not token.endswith("/>"):
                open_tags.append(tag)
                out.append(token)
            continue
        size = _utf16_len(html.unescape(token))
        if used + size > budget:
            break
        out.append(token)
        used += size
    # Drop tags opened right before the cut with nothing inside
    while open_tags and out and out[-1].startswith("<") and not out[-1].startswith("</"):
        out.pop()
        open_tags.pop()
    out.append(html.escape(ellipsis, quote=False))
    out.extend(f"</{tag}>" for tag in reversed(open_tags))
    return "".join(out)


def entities_to_html(text, entities):
    """Text of a Telegram message as the stored form: escaped, with its hidden links (text links, mentions of users
    without a username) as <a> tags. Other formatting is dropped; bare URLs stay as typed."""
    if not text:
        return ""
    data = text.encode("utf-16-le")
    links = sorted(
        (e for e in entities or () if getattr(e, "type", None) in LINK_ENTITY_TYPES),
        key=lambda e: e.offset,
    )
    out, pos = [], 0
    for entity in links:
        start, end = entity.offset * 2, (entity.offset + entity.length) * 2
        if start < pos:
            continue  # overlapping links cannot happen in Telegram; keep the first
        url = entity.url if entity.type == "text_link" else f"tg://user?id={entity.user.id}"
        out.append(html.escape(data[pos:start].decode("utf-16-le"), quote=False))
        inner = data[start:end].decode("utf-16-le")
        out.append(_link(url, inner) if _safe_url(url) and inner.strip() else html.escape(inner, quote=False))
        pos = end
    out.append(html.escape(data[pos:].decode("utf-16-le"), quote=False))
    return "".join(out)


def message_html(message):
    """The text or caption of a message in the stored form ("" without text)."""
    if not message:
        return ""
    text = getattr(message, "text", None)
    if text:
        return entities_to_html(text, getattr(message, "entities", None))
    caption = getattr(message, "caption", None)
    if caption:
        return entities_to_html(caption, getattr(message, "caption_entities", None))
    return ""


def strip_command(rich_text):
    """Removes the leading /command (and @bot) with its whitespace."""
    return _COMMAND_RE.sub("", rich_text or "", count=1).strip()


def command_argument_html(message):
    """Text after the command word, in the stored form (links kept), or ""."""
    return strip_command(message_html(message))
