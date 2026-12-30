"""An HTML file as a tree with line numbers, with the styles its CSS gives each element.
Built on the parser of the standard library. Scripts are never run."""

from __future__ import annotations

import re
from collections.abc import Iterator
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
BLOCK = {"address", "article", "aside", "blockquote", "details", "div", "dl", "fieldset", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "main", "nav", "ol", "p", "pre", "section", "table", "ul"}
# An element that begins ends one of these, up to the nearest of the others.
ENDS = {
    "li": ({"li"}, {"ul", "ol", "menu"}), "dt": ({"dt", "dd"}, {"dl"}), "dd": ({"dt", "dd"}, {"dl"}), "option": ({"option"}, {"select", "datalist"}), "optgroup": ({"option", "optgroup"}, {"select"}),
    "td": ({"td", "th"}, {"tr", "table"}), "th": ({"td", "th"}, {"tr", "table"}), "tr": ({"tr"}, {"table"}), "tbody": ({"thead", "tbody"}, {"table"}), "tfoot": ({"thead", "tbody"}, {"table"}),
    "body": ({"head"}, {"html"}), **dict.fromkeys(BLOCK, ({"p"}, {"button", "td", "th", "div", "section", "article", "li", "body", "table"})),
}
UNSEEN = {"head", "script", "style", "template", "noscript", "title", "datalist"}
SIZES = {"xx-small": 9.0, "x-small": 10.0, "small": 13.0, "medium": 16.0, "large": 18.0, "x-large": 24.0, "xx-large": 32.0}
HEADS = {"h1": 2.0, "h2": 1.5, "h3": 1.17, "h4": 1.0, "h5": 0.83, "h6": 0.67}
NAMED = dict(p.split(":") for p in """black:000000 white:ffffff red:ff0000 green:008000 blue:0000ff yellow:ffff00 gray:808080 grey:808080 silver:c0c0c0 maroon:800000 olive:808000 lime:00ff00 aqua:00ffff cyan:00ffff
teal:008080 navy:000080 fuchsia:ff00ff magenta:ff00ff purple:800080 orange:ffa500 pink:ffc0cb brown:a52a2a gold:ffd700 darkgray:a9a9a9 darkgrey:a9a9a9 lightgray:d3d3d3 lightgrey:d3d3d3 dimgray:696969 dimgrey:696969
whitesmoke:f5f5f5 gainsboro:dcdcdc darkred:8b0000 darkgreen:006400 darkblue:00008b crimson:dc143c tomato:ff6347 coral:ff7f50 salmon:fa8072 orangered:ff4500 darkorange:ff8c00 khaki:f0e68c beige:f5f5dc ivory:fffff0
lightblue:add8e6 skyblue:87ceeb steelblue:4682b4 royalblue:4169e1 dodgerblue:1e90ff slategray:708090 slategrey:708090 lightgreen:90ee90 seagreen:2e8b57 forestgreen:228b22 indigo:4b0082 violet:ee82ee rebeccapurple:663399
aliceblue:f0f8ff ghostwhite:f8f8ff snow:fffafa linen:faf0e6 lavender:e6e6fa midnightblue:191970 lightyellow:ffffe0 chocolate:d2691e sienna:a0522d tan:d2b48c turquoise:40e0d0 plum:dda0dd orchid:da70d6""".split())
Color = tuple[float, float, float, float]


class Node:
    def __init__(self, tag: str, attrs: dict[str, str], line: int, parent: Node | None):
        self.tag, self.attrs, self.line, self.parent = tag, attrs, line, parent
        self.children: list[Node | str] = []
        self.style: dict[str, str] = {}
        self.size: float | None = 16.0
        self.gone = self.unseen = self.mute = False  # not drawn at all, not told to a screen reader, marked aria-hidden
        self.shown = "visible"

    def get(self, name: str) -> str:
        return self.attrs.get(name, "")

    def up(self) -> Iterator[Node]:
        node: Node | None = self
        while node is not None:
            yield node
            node = node.parent

    def below(self) -> Iterator[Node]:
        todo = [c for c in reversed(self.children) if isinstance(c, Node)]
        while todo:
            node = todo.pop()
            yield node
            if node.tag != "template":  # what is inside one is not a part of the page
                todo += [c for c in reversed(node.children) if isinstance(c, Node)]


class Page(HTMLParser):
    def __init__(self, text: str):
        super().__init__(convert_charrefs=True)
        self.root = self.at = Node("", {}, 1, None)
        self.feed(text)
        self.close()
        self.nodes = list(self.root.below())
        self.ids: dict[str, list[Node]] = {}
        for n in self.nodes:
            if n.get("id"):
                self.ids.setdefault(n.get("id"), []).append(n)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("html", "body") and (old := next((n for n in self.at.up() if n.tag == tag), None)):
            old.attrs = {**dict((k, v or "") for k, v in attrs), **old.attrs}
            return
        ends, until = ENDS.get(tag, (set(), set()))
        for n in self.at.up() if ends else ():
            if n.tag in until:
                break
            if n.tag in ends:
                self.at = n.parent or self.root
                break
        # The first of two attributes with one name counts.
        node = Node(tag, {k: v or "" for k, v in reversed(attrs)}, self.getpos()[0], self.at)
        self.at.children.append(node)
        if tag not in VOID:
            self.at = node

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        # A slash ends an element only inside a drawing.
        if self.at.tag == tag and tag not in VOID and any(n.tag == "svg" for n in self.at.up()):
            self.at = self.at.parent or self.root

    def handle_endtag(self, tag: str) -> None:
        for n in self.at.up():
            if n.tag == tag:
                self.at = n.parent or self.root
                return
            if n.tag in ("td", "th", "table", "button") and tag not in ("table", "tr", "tbody", "thead", "tfoot", "body", "html"):
                return

    def handle_data(self, data: str) -> None:
        self.at.children.append(data)


def color(raw: str) -> Color | None:
    raw = raw.strip().lower()
    if raw == "transparent":
        return 0.0, 0.0, 0.0, 0.0
    raw = "#" + NAMED[raw] if raw in NAMED else raw
    if m := re.fullmatch(r"#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", raw):
        h = m[1] if len(m[1]) > 4 else "".join(c * 2 for c in m[1])
        r, g, b, a = (int(h[i : i + 2] or "ff", 16) for i in (0, 2, 4, 6))
        return float(r), float(g), float(b), a / 255
    if m := re.fullmatch(r"(rgb|hsl)a?\(([^()]*)\)", raw):
        parts = [p for p in re.split(r"[\s,/]+", m[2].strip()) if p]
        try:
            v = [float(p.rstrip("%deg")) * ((2.55 if m[1] == "rgb" and i < 3 else 0.01) if p.endswith("%") else 1) for i, p in enumerate(parts)]
        except ValueError:
            return None
        if len(v) not in (3, 4):
            return None
        a = min(1.0, max(0.0, v[3])) if len(v) == 4 else 1.0
        if m[1] == "rgb":
            return (*(min(255.0, max(0.0, x)) for x in v[:3]), a)  # type: ignore[return-value]
        import colorsys

        r, g, b = colorsys.hls_to_rgb(v[0] / 360 % 1, v[2], v[1])
        return r * 255, g * 255, b * 255, a
    return None


Rule = tuple[tuple[int, int, int], int, list[tuple[str, re.Match]], dict[str, tuple[str, bool]]]
PART = re.compile(r"(?P<tag>[a-z][\w-]*|\*)?(?P<rest>(?:[.#][\w-]+|\[[\w-]+(?:=[\"']?[^\"'\]]*[\"']?)?\])*)", re.I)


def declared(text: str) -> dict[str, tuple[str, bool]]:
    out = {}
    for part in re.split(r";(?![^(]*\))", text):
        name, colon, value = part.partition(":")
        if colon and value.strip():
            hard = bool(re.search(r"!\s*important", value, re.I))
            name = name.strip()
            out[name if name.startswith("--") else name.lower()] = re.sub(r"!\s*important", "", value, flags=re.I).strip(), hard
    return out


def sheet(text: str, start: int = 0) -> tuple[list[Rule], int]:
    """The rules of a style sheet, and how many that set a color could not be read.
    Rules for a pointer, print or a narrow screen do not count, since they do not always hold."""
    text, rules, left = re.sub(r"/\*.*?\*/", " ", text, flags=re.S), [], 0
    at = 0
    while (brace := text.find("{", at)) >= 0:
        head, depth, end = text[at:brace].rpartition(";")[2].strip(), 1, brace + 1
        while end < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        body, at = text[brace + 1 : end - 1 if not depth else end], end
        if head.startswith("@"):
            if re.match(r"@(supports|layer|media\s+(only\s+)?(screen|all)\s*$)", head, re.I):
                more, lost = sheet(body, start + len(rules))
                rules, left = rules + more, left + lost
            continue
        given = declared(body)
        for one in re.split(r",(?![^(\[]*[)\]])", head):
            one = re.sub(r":root\b", "html", one.strip())
            if re.search(r":(hover|focus|active|visited|focus-visible|focus-within|disabled|target|before|after|checked|placeholder|selection)\b|::", one):
                continue
            pieces = re.findall(r"([>+~]|\s|^)\s*([^\s>+~]+)", re.sub(r"\s*([>+~])\s*", r"\1", one))
            parts = [(c.strip() or " ", PART.fullmatch(p)) for c, p in pieces]
            if not parts or any(p is None or c in "+~" for c, p in parts):
                left += any(k in given for k in ("color", "background", "background-color"))
                continue
            rest = " ".join(p["rest"] or "" for _, p in parts)
            rank = rest.count("#"), len(re.findall(r"\.|\[", rest)), sum(bool(p["tag"]) and p["tag"] != "*" for _, p in parts)
            rules.append((rank, start + len(rules), parts, given))
    return rules, left


def fits(node: Node, part: re.Match) -> bool:
    if part["tag"] and part["tag"] not in ("*", node.tag) and part["tag"].lower() != node.tag:
        return False
    for bit in re.findall(r"[.#][\w-]+|\[[^\]]*\]", part["rest"] or ""):
        if bit[0] == "." and bit[1:] not in node.get("class").split() or bit[0] == "#" and bit[1:] != node.get("id"):
            return False
        if bit[0] == "[":
            name, equal, value = bit[1:-1].partition("=")
            if name.lower() not in node.attrs or equal and node.get(name.lower()) != value.strip("\"'"):
                return False
    return True


def matches(node: Node, parts: list[tuple[str, re.Match]]) -> bool:
    if not fits(node, parts[-1][1]):
        return False
    if len(parts) == 1:
        return True
    above = list(node.parent.up()) if node.parent else []
    return any(matches(a, parts[:-1]) for a in (above[:1] if parts[-1][0] == ">" else above))


def dress(page: Page, rules: list[Rule]) -> None:
    """Gives every element the styles that hold for it, its size of text, and whether it shows."""
    index: dict[str, list[Rule]] = {}
    for rule in rules:
        last = rule[2][-1][1]
        bits = re.findall(r"[.#][\w-]+", last["rest"] or "")
        index.setdefault(bits[0] if bits else (last["tag"] or "*").lower(), []).append(rule)
    for n in page.nodes:
        near = {n.tag, "*", "#" + n.get("id"), *("." + c for c in n.get("class").split())}
        won: dict[str, tuple[tuple, str]] = {}
        found = [(rank, order, given) for key in near for rank, order, parts, given in index.get(key, ()) if matches(n, parts)]
        for rank, order, given in [*found, ((9999, 0, 0), 0, declared(n.get("style")))]:
            for name, (value, hard) in given.items():
                key = hard, rank, order
                if name not in won or key >= won[name][0]:
                    won[name] = key, value
        style = {k: v for k, (_, v) in won.items()}
        for k, v in style.items():
            for _ in range(8):  # a value may name another one
                if not (m := re.search(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*))?\)", v)):
                    break
                v = v[: m.start()] + next((a.style[m[1]] for a in n.up() if m[1] in a.style), style.get(m[1], m[2] or "?")) + v[m.end() :]
            style[k] = v
        if "background" in won and won["background"][0] > won.get("background-color", ((False, (-1, 0, 0), 0), ""))[0]:
            full = style["background"]
            style["background-color"] = next((w for w in re.findall(r"[\w-]+\([^()]*\)|#\w+|[\w-]+", full) if color(w)), "transparent" if "?" not in full and not re.search(r"\b(inherit|currentcolor)\b|(oklch|oklab|lab|lch|color|hwb)\(", full, re.I) else "?")
            if re.search(r"url\(|gradient|\?", full, re.I):
                style["background-image"] = full
        n.style, up = style, n.parent
        n.size = up.size if up else 16.0
        if n.tag in HEADS and n.size:
            n.size *= HEADS[n.tag]
        raw = style.get("font-size", "").lower() or next(iter(re.findall(r"(?<![\w.])[\d.]+(?:px|pt|em|rem|%)", style.get("font", ""))), "")
        if m := re.fullmatch(r"([\d.]+)(px|pt|em|rem|%)", raw):
            by = {"px": 1, "pt": 4 / 3, "rem": 16, "em": up.size if up else 16, "%": (up.size or 0) / 100 if up else 0.16}[m[2]]
            n.size = float(m[1]) * by if by else None
        elif raw and raw not in ("inherit", "1em"):
            n.size = SIZES.get(raw)
        off = up is not None and up.gone
        n.gone = off or n.tag in UNSEEN or style.get("display") == "none" or "hidden" in n.attrs or (n.tag == "input" and n.get("type").lower() == "hidden")
        n.shown = style.get("visibility") or (up.shown if up else "visible")
        n.mute = n.get("aria-hidden").lower() == "true" or up is not None and up.mute
        n.unseen = n.gone or n.mute or n.shown in ("hidden", "collapse")


def over(top: Color, under: Color) -> Color:
    """One color painted over another. Both may let light through."""
    a = top[3] + under[3] * (1 - top[3])
    return (*((t * top[3] + u * under[3] * (1 - top[3])) / a if a else 0.0 for t, u in zip(top[:3], under[:3])), a)  # type: ignore[return-value]


def painted(node: Node) -> tuple[Color, Color] | None:
    """The colors of an element's text and of what lies behind it, or None where the files do not tell."""
    giver = next((n for n in node.up() if n.style.get("color", "inherit").lower() not in ("inherit", "unset", "currentcolor") or n.tag == "a" and "href" in n.attrs or n.tag == "button"), None)
    own = (giver.style.get("color") if giver else None) or ("#0000ee" if giver and giver.tag == "a" else "#000")
    text, behind = color(own), (0.0, 0.0, 0.0, 0.0)
    if text is None:
        return None
    for n in node.up():
        s = n.style
        if behind[3] < 0.999:
            if s.get("background-image", "none").lower() != "none" or s.get("text-shadow", "none").lower() != "none" or s.get("position") in ("absolute", "fixed", "sticky") and "background-color" not in s:
                return None
            fill = color(s.get("background-color", "#efefef" if n.tag == "button" else "transparent"))
            if fill is None:
                return None
            text, behind = over(text, fill), over(behind, fill)
        elif s.get("text-shadow", "none").lower() != "none":
            return None
        if "opacity" in s or "filter" in s or "mix-blend-mode" in s:
            try:
                clear = min(1.0, float(s["opacity"].rstrip("%")) / (100 if "%" in s["opacity"] else 1))
            except (KeyError, ValueError):
                return None
            text, behind = (*text[:3], text[3] * clear), (*behind[:3], behind[3] * clear)
    white = (255.0, 255.0, 255.0, 1.0)
    return over(text, white), over(behind, white)


def bold(node: Node) -> bool:
    for n in node.up():
        raw = n.style.get("font-weight", "") or ("bold" if re.search(r"\b(bold|[6-9]00)\b", n.style.get("font", "")) else "")
        if raw and raw != "inherit":
            return raw in ("bold", "bolder") or raw.isdigit() and int(raw) >= 700
        if n.tag in {"b", "strong", "th", *HEADS}:
            return True
    return False


def ratio(a: Color, b: Color) -> float:
    """The contrast ratio as WCAG 2.2 defines it."""
    def light(c: Color) -> float:
        r, g, b = (v / 255 / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in c[:3])
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    x, y = sorted((light(a), light(b)))
    return (y + 0.05) / (x + 0.05)
