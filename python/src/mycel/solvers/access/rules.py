"""What can be told from the source of a page, each with the success criterion of WCAG 2.2 it belongs to."""

from __future__ import annotations

import re
from collections.abc import Iterator

from .page import HEADS, Node, Page, bold, painted, ratio

# rule: criterion, and whether it fails the criterion or only asks a person to look
RULES = {
    "image without alternative": ("1.1.1", "fails"), "alternative is a file name": ("1.1.1", "fails"), "image button without name": ("1.1.1", "fails"),
    "field without label": ("4.1.2", "fails"), "only a placeholder as label": ("3.3.2", "look"), "button without name": ("4.1.2", "fails"), "link without name": ("2.4.4", "fails"),
    "link text says little": ("2.4.4", "look"), "frame without title": ("4.1.2", "fails"), "hidden but can take focus": ("4.1.2", "fails"), "id used twice": ("4.1.2", "look"),
    "label points to an id used twice": ("1.3.1", "fails"), "empty heading": ("1.3.1", "look"), "heading level skipped": ("1.3.1", "look"), "table without header cells": ("1.3.1", "look"),
    "headers name no cell of the table": ("1.3.1", "fails"), "page without title": ("2.4.2", "fails"), "page without language": ("3.1.1", "fails"), "language of page unknown": ("3.1.1", "fails"),
    "language of part unknown": ("3.1.2", "fails"), "focus order set by hand": ("2.4.3", "look"), "page reloads by itself": ("2.2.1", "fails"), "zoom is blocked": ("1.4.4", "fails"),
    "contrast too low": ("1.4.3", "fails"), "text in the color of its background": ("1.4.3", "look"),
}
# The two-letter codes of ISO 639-1. A code of three letters is taken as it is, unless the language has one of two.
LANGUAGES = set("""aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br bs ca ce ch co cr cs cu cv cy da de dv dz ee el en eo es et eu fa ff fi fj fo fr fy ga gd gl gn gu gv ha he hi ho hr ht hu hy hz ia id ie ig ii ik io is it iu ja
jv ka kg ki kj kk kl km kn ko kr ks ku kv kw ky la lb lg li ln lo lt lu lv mg mh mi mk ml mn mr ms mt my na nb nd ne ng nl nn no nr nv ny oc oj om or os pa pi pl ps pt qu rm rn ro ru rw sa sc sd se sg sh si sk sl sm sn so sq sr ss st su sv sw ta te tg th ti tk
tl tn to tr ts tt tw ty ug uk ur uz ve vi vo wa wo xh yi yo za zh zu""".split())
LONG = set("eng spa fra fre deu ger ita por rus zho chi jpn ara nld dut pol swe nor dan fin ces cze ell gre hun tur heb hin kor ukr vie ron rum bul hrv srp slk slo cat".split())
CONTENT = {"button", "link", "heading", "checkbox", "radio", "switch", "menuitem", "menuitemcheckbox", "menuitemradio", "option", "tab", "treeitem", "summary"}  # named by what is inside
FIELDS = {"checkbox", "combobox", "listbox", "menuitemcheckbox", "menuitemradio", "radio", "searchbox", "slider", "spinbutton", "switch", "textbox"}
ROLES = {"button": "button", "select": "listbox", "textarea": "textbox", "summary": "summary", "iframe": "frame", "img": "img", **dict.fromkeys(HEADS, "heading")}
INPUTS = {"button": "button", "submit": "button", "reset": "button", "image": "button", "hidden": "", "checkbox": "checkbox", "radio": "radio", "range": "slider"}
REFRESH = re.compile(r"\s*(\d+)(?:\.\d*)?\s*($|[;,\s])")  # a page follows only the first of these
VAGUE = {"click here", "here", "more", "read more", "learn more", "link", "this", "this link", "details", "continue", "go", "click"}


def role(n: Node) -> str:
    given = n.get("role").lower().split()
    if given and not (given[0] in ("none", "presentation") and (focusable(n) or any(a.startswith("aria-") and a != "aria-hidden" for a in n.attrs))):
        return "link" if given[0] in ("doc-biblioref", "doc-backlink", "doc-noteref", "doc-glossref") else "none" if given[0] == "presentation" else given[0]
    if n.tag in ("a", "area"):
        return "link" if "href" in n.attrs else ""
    if n.tag == "input":
        return INPUTS.get(n.get("type").lower(), "textbox")
    return ROLES.get(n.tag, "")


def focusable(n: Node) -> bool:
    if n.gone or n.shown == "hidden":
        return False
    if re.fullmatch(r"\s*[+-]?\d+\s*", n.get("tabindex")):
        return int(n.get("tabindex")) >= 0
    if n.tag in ("button", "select", "textarea", "input"):
        return not dead(n)
    return n.tag == "summary" or n.tag in ("a", "area") and "href" in n.attrs


def dead(n: Node) -> bool:
    return "disabled" in n.attrs and n.tag in ("button", "select", "textarea", "input", "fieldset") or any(a.tag == "fieldset" and "disabled" in a.attrs for a in n.up())


def inside(n: Node, all_of: bool = False, leave: Node | None = None) -> str:
    """The text a screen reader takes from inside an element. With `all_of`, also what is hidden."""
    words: list[str] = []
    todo: list[Node | str] = list(reversed(n.children))
    while todo:
        c = todo.pop()
        if isinstance(c, str):
            words.append(c)
        elif c is leave or c.tag in ("script", "style", "template") or c.unseen and not all_of:
            continue
        elif own := c.get("aria-label").strip() or (c.get("alt").strip() if role(c) != "none" else ""):
            words.append(f" {own} ")
        else:
            words += [" "] * (c.tag not in ("b", "i", "em", "strong", "span"))
            if c.get("title").strip() and not any(c.children):
                words.append(c.get("title"))
            todo += reversed(c.children)
    return " ".join("".join(words).split())


def name(page: Page, n: Node) -> str:
    """What a screen reader calls an element."""
    by = [page.ids[i][0] for i in n.get("aria-labelledby").split() if i in page.ids]
    if said := " ".join(b.get("aria-label") or b.get("alt") or inside(b, True) for b in by).strip():
        return said
    if said := n.get("aria-label").strip():
        return said
    if n.tag in ("img", "area") or n.tag == "input" and n.get("type").lower() == "image":
        if said := n.get("alt").strip():
            return said
    elif n.tag == "input" and n.get("type").lower() in ("button", "submit", "reset"):
        if said := n.get("value").strip() or ("send" if "value" not in n.attrs and n.get("type").lower() != "button" else ""):
            return said
    if n.tag in ("input", "select", "textarea", "button"):
        labels = [m for m in page.nodes if m.tag == "label" and m.get("for") and m.get("for") == n.get("id")] + [m for m in n.up() if m.tag == "label" and not m.get("for")]
        if said := " ".join(inside(m, leave=n) for m in labels).strip():
            return said
    if n.tag == "svg" and (said := " ".join(inside(c, True) for c in n.children if isinstance(c, Node) and c.tag == "title")):
        return said
    if role(n) in CONTENT and n.tag != "input" and (said := inside(n)):
        return said
    for b in by if role(n) in CONTENT or n.tag in ("a", "button") else ():
        if said := inside(b, True):
            return said
    # A linked picture passes its own name on.
    for c in n.below() if role(n) in CONTENT else ():
        if not c.unseen and (c.get("aria-labelledby") or c.tag == "svg") and role(c) != "none" and (said := name(page, c)):
            return said
    return n.get("title").strip() or n.get("placeholder").strip()


def language(tag: str) -> bool:
    first = tag.strip().split("-")[0].lower()
    return first in LANGUAGES or bool(re.fullmatch(r"[a-z]{3}", first)) and first not in LONG


def speaks(n: Node) -> bool:
    """Whether some text takes its language from this element and from no other one inside it."""
    todo = [n]
    while todo:
        c = todo.pop()
        if any(isinstance(t, str) and t.strip() for t in c.children) or c.get("alt").strip():
            return True
        todo += [m for m in c.children if isinstance(m, Node) and not m.gone and not m.get("lang")]
    return False


def look(page: Page) -> Iterator[tuple[str, Node, str]]:
    """Every rule that an element breaks, with what to say about it."""
    top = next((n for n in page.nodes if n.tag == "html"), None) or Node("html", {}, 1, None)
    # A piece of a page that a program puts into others has no title or language of its own.
    whole = any(n.tag in ("html", "body", "head") for n in page.nodes)
    title = next((n for n in page.nodes if n.tag == "title" and not any(a.tag == "svg" for a in n.up())), None)
    if whole and (title is None or not "".join(c for c in title.children if isinstance(c, str)).strip()):
        yield "page without title", title or top, "The page has no title, or an empty one."
    tag = top.get("lang").strip()
    if whole and not tag:
        yield "page without language", top, "The html element has no lang, so a screen reader may read the page with the wrong voice."
    elif tag and not language(tag):
        yield "language of page unknown", top, f'lang="{tag}" is no language code. English is "en".'
    level = 0
    for n in page.nodes:
        kind = role(n)
        if n.tag == "meta":
            again = [m for m in page.nodes if m.get("http-equiv").lower() == "refresh" and REFRESH.match(m.get("content"))][:1]
            yield from meta(n, n in again)
        if n is not top and n.tag != "html" and "lang" in n.attrs and not n.gone and n.get("lang") and not language(n.get("lang")) and speaks(n):
            yield "language of part unknown", n, f'lang="{n.get("lang")}" is no language code.'
        if n.get("aria-hidden").lower() == "true" and not n.gone:
            for c in [n, *n.below()]:
                if focusable(c):
                    yield "hidden but can take focus", c, "A screen reader is told to skip this, and the keyboard still stops there."
        if n.unseen:
            continue
        if re.fullmatch(r"\s*\+?\d+\s*", n.get("tabindex")) and int(n.get("tabindex")) > 0:
            yield "focus order set by hand", n, f"tabindex={n.get('tabindex').strip()} moves this before everything else on the page. Check that the order still makes sense."
        said = name(page, n)
        if kind == "img" or kind in ("graphics-document", "graphics-symbol"):
            if n.tag == "img" and n.attrs.get("alt") == "" and not n.get("aria-label") and not n.get("aria-labelledby"):
                pass  # marked as decoration
            elif not said:
                yield "image without alternative", n, "A screen reader can say nothing about this picture. Add alt, or an empty alt if it is only decoration."
            elif re.fullmatch(r"\S+\.(jpe?g|png|gif|webp|svg|bmp)|(img|dsc|image|photo)[_-]?\d+", said, re.I):
                yield "alternative is a file name", n, f'"{said}" is the name of a file. Say what the picture shows.'
        elif n.tag == "input" and n.get("type").lower() == "image":
            if not said:
                yield "image button without name", n, "A button that is a picture needs an alt that says what it does."
        elif kind in ("button", "summary", "link") and not said:
            what = "link" if kind == "link" else "button"
            yield f"{what} without name", n, f"Nothing says what this {what} does. Give it text, or an aria-label."
        elif kind == "link" and said.lower().strip(" .>»…") in VAGUE:
            yield "link text says little", n, f'"{said}" does not say where the link leads. Check that the sentence around it does.'
        elif kind == "heading":
            depth = int(n.get("aria-level")) if n.get("aria-level").isdigit() else int(n.tag[1]) if n.tag in HEADS else 2
            if not said:
                yield "empty heading", n, "A heading without text. Remove it, or fill it."
            elif level and depth > level + 1:
                yield "heading level skipped", n, f"A heading of level {depth} follows one of level {level}."
            level = depth if said else level
        elif kind in FIELDS:
            if not said:
                yield "field without label", n, "Nothing says what to enter here. Add a label with for, or an aria-label."
            elif n.tag in ("input", "textarea") and said == n.get("placeholder").strip() and said != n.get("title").strip() and said != n.get("aria-label").strip():
                yield "only a placeholder as label", n, "The placeholder goes away when somebody types. Add a label that stays."
        elif n.tag in ("iframe", "frame") and kind == "frame" and not said and not n.get("tabindex").strip().startswith("-"):
            yield "frame without title", n, "Give the frame a title that says what is in it."
        if n.tag == "table" and kind in ("", "table", "grid"):
            yield from table(n)
    used = {i for n in page.nodes for a in ("for", "aria-labelledby", "aria-describedby", "headers", "aria-controls") for i in n.get(a).split()}
    for i, nodes in page.ids.items():
        for n in nodes[1:]:
            yield ("label points to an id used twice" if i in used else "id used twice"), n, f'id="{i}" is used in line {nodes[0].line} already.' + (" A label or a table refers to it, and only the first one is found." if i in used else "")


def meta(n: Node, first: bool) -> Iterator[tuple[str, Node, str]]:
    if first and 0 < (seconds := int(REFRESH.match(n.get("content"))[1])) <= 72000:  # type: ignore[index]
        yield "page reloads by itself", n, f"The page changes by itself after {seconds} seconds, and nobody can stop it."
    if n.get("name").lower() == "viewport":
        said = {k.strip().lower(): v.strip().lower() for k, _, v in (p.partition("=") for p in re.split(r"[,;]", n.get("content")))}

        def value(key: str, words: dict[str, float]) -> float | None:
            raw = said.get(key, "")
            number = re.match(r"-?\d+(\.\d+)?", raw)
            return None if not raw else float(number[0]) if number else words.get(raw, 0.0)

        most = value("maximum-scale", {"yes": 1.0, "device-width": 10.0, "device-height": 10.0})
        may = value("user-scalable", {"yes": 1.0, "device-width": 1.0, "device-height": 1.0})
        if may is not None and abs(may) < 1 or most is not None and 0 <= most < 2:
            yield "zoom is blocked", n, "Visitors cannot enlarge the page to twice its size. Remove user-scalable and maximum-scale."


def table(n: Node) -> Iterator[tuple[str, Node, str]]:
    cells = [c for c in n.below() if c.tag in ("td", "th") and next(a for a in c.up() if a.tag == "table" or a is n) is n]
    here = {c.get("id"): c for c in cells if c.get("id")}
    for c in cells:
        lost = [i for i in c.get("headers").split() if i not in here or here[i] is c]
        if lost and not c.unseen:
            yield "headers name no cell of the table", c, f'headers="{" ".join(lost)}" is not the id of another cell in this table.'
    rows = {id(c.parent) for c in cells}
    if len(rows) > 1 and len(cells) > len(rows) and not any(c.tag == "th" or c.get("role") in ("columnheader", "rowheader") or c.get("scope") for c in cells):
        yield "table without header cells", n, "No cell is marked as a header. If the table holds data, mark them with th."


def contrast(page: Page) -> Iterator[tuple[Node, dict | None]]:
    """Every element with text of its own: its colors and ratio, or None where the files do not tell."""
    silent: set[int] = set()
    for n in page.nodes:
        if dead(n) or n.get("aria-disabled").lower() == "true":
            silent |= {id(n), *map(id, n.below())}
            names = {*n.get("aria-labelledby").split()}
            for m in page.nodes:
                if m.get("id") in names or m.tag == "label" and (m.get("for") and m.get("for") == n.get("id") or any(a is m for a in n.up())):
                    silent |= {id(m), *map(id, m.below())}
    for n in page.nodes:
        text = " ".join("".join(c for c in n.children if isinstance(c, str)).split())
        if len(text) < 2 or not any(c.isalnum() for c in text) or id(n) in silent or n.gone or n.shown == "hidden" or n.tag in ("option", "select", "textarea", "") or any(a.tag == "svg" for a in n.up()):
            continue
        colors = painted(n)
        if colors is None:
            yield n, None
            continue
        is_large = None if n.size is None else n.size >= 23.99 or n.size >= 18.65 and bold(n)
        rate, needed = ratio(*colors), 3.0 if is_large else 4.5
        if is_large is None and 3 <= rate < 4.5:
            yield n, None
            continue
        yield n, {"text": "#" + "".join(f"{round(v):02x}" for v in colors[0][:3]), "background": "#" + "".join(f"{round(v):02x}" for v in colors[1][:3]), "needed": needed}


# Every criterion of WCAG 2.2 at levels A and AA, as https://www.w3.org/TR/WCAG22/ lists them.
CRITERIA = [(c, level, name) for c, level, name in (row.split(" ", 2) for row in """1.1.1 A Non-text Content
1.2.1 A Audio-only and Video-only (Prerecorded)
1.2.2 A Captions (Prerecorded)
1.2.3 A Audio Description or Media Alternative (Prerecorded)
1.2.4 AA Captions (Live)
1.2.5 AA Audio Description (Prerecorded)
1.3.1 A Info and Relationships
1.3.2 A Meaningful Sequence
1.3.3 A Sensory Characteristics
1.3.4 AA Orientation
1.3.5 AA Identify Input Purpose
1.4.1 A Use of Color
1.4.2 A Audio Control
1.4.3 AA Contrast (Minimum)
1.4.4 AA Resize Text
1.4.5 AA Images of Text
1.4.10 AA Reflow
1.4.11 AA Non-text Contrast
1.4.12 AA Text Spacing
1.4.13 AA Content on Hover or Focus
2.1.1 A Keyboard
2.1.2 A No Keyboard Trap
2.1.4 A Character Key Shortcuts
2.2.1 A Timing Adjustable
2.2.2 A Pause, Stop, Hide
2.3.1 A Three Flashes or Below Threshold
2.4.1 A Bypass Blocks
2.4.2 A Page Titled
2.4.3 A Focus Order
2.4.4 A Link Purpose (In Context)
2.4.5 AA Multiple Ways
2.4.6 AA Headings and Labels
2.4.7 AA Focus Visible
2.4.11 AA Focus Not Obscured (Minimum)
2.5.1 A Pointer Gestures
2.5.2 A Pointer Cancellation
2.5.3 A Label in Name
2.5.4 A Motion Actuation
2.5.7 AA Dragging Movements
2.5.8 AA Target Size (Minimum)
3.1.1 A Language of Page
3.1.2 AA Language of Parts
3.2.1 A On Focus
3.2.2 A On Input
3.2.3 AA Consistent Navigation
3.2.4 AA Consistent Identification
3.2.6 A Consistent Help
3.3.1 A Error Identification
3.3.2 A Labels or Instructions
3.3.3 AA Error Suggestion
3.3.4 AA Error Prevention (Legal, Financial, Data)
3.3.7 A Redundant Entry
3.3.8 AA Accessible Authentication (Minimum)
4.1.2 A Name, Role, Value
4.1.3 AA Status Messages""".splitlines())]
