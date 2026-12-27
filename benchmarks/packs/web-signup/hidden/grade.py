import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.open, self.labels, self.title = [], [], [], ""

    def handle_starttag(self, tag, attrs):
        attrs = {key: value or "" for key, value in attrs}
        self.tags.append((tag, attrs))
        if tag == "label":
            self.labels.append({"for": attrs.get("for"), "text": "", "holds": 0})
        if tag == "input" and "label" in self.open:
            self.labels[-1]["holds"] += 1
            self.labels[-1]["for"] = self.labels[-1]["for"] or attrs.get("id")
        if tag not in ("input", "meta", "link", "br", "img", "hr"):
            self.open.append(tag)

    def handle_endtag(self, tag):
        if tag in self.open:
            while self.open.pop() != tag:
                pass

    def handle_data(self, data):
        if "label" in self.open:
            self.labels[-1]["text"] += data
        if "title" in self.open:
            self.title += data


page = Page()
page.feed(Path("index.html").read_text(encoding="utf-8"))
css = re.sub(r"/\*.*?\*/", "", Path("style.css").read_text(encoding="utf-8"), flags=re.S)
plain = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*\s*\}", "", css)


def style(selector):
    found = {}
    for names, body in re.findall(r"([^{}]+)\{([^{}]*)\}", plain):
        if any(name.strip().split(" ")[-1] == selector or name.strip().endswith(selector) for name in names.split(",")):
            for line in body.split(";"):
                if ":" in line:
                    key, value = line.split(":", 1)
                    found[key.strip().lower()] = value.strip().lower()
    return found


def light(color):
    color = re.search(r"#([0-9a-f]{6}|[0-9a-f]{3})\b", color).group(1)
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    parts = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    a, b = sorted((light(a), light(b)))
    return (b + 0.05) / (a + 0.05)


def attrs(tag, **wanted):
    return [a for t, a in page.tags if t == tag and all(a.get(k) == v for k, v in wanted.items())]


def problems(**values):
    base = {"name": "Ann", "email": "ann@example.com", "password": "abcdefghi1", **values}
    code = f"console.log(JSON.stringify(Object.keys(require('./validate.js').validate({json.dumps(base)}))))"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30).stdout)


def labels():
    return all(
        any(l["for"] == name and l["text"].strip() for l in page.labels) and attrs("input", id=name, name=name)
        for name in ("name", "email", "password")
    )


def errors_are_read_out():
    box = [a for t, a in page.tags if a.get("id") == "errors"][0]
    return box.get("role") in ("alert", "status") or box.get("aria-live") in ("polite", "assertive")


def hint_contrast():
    return contrast(style(".hint")["color"], "#ffffff") >= 4.5


def button_contrast():
    rule = style("button")
    return contrast(rule["color"], rule.get("background-color") or rule["background"]) >= 4.5


def fits_a_phone():
    view = attrs("meta", name="viewport")
    card = style(".card")
    width = card.get("width", "auto")
    fixed = re.fullmatch(r"([\d.]+)(px|rem|em)", width)
    return bool(view) and "device-width" in view[0]["content"] and (not fixed or "%" in card.get("max-width", "") or "vw" in card.get("max-width", ""))


def not_too_wide():
    card = style(".card")
    return "640px" in card.get("max-width", "") + card.get("width", "") or "40rem" in card.get("max-width", "") + card.get("width", "")


def title_and_language():
    return bool(page.title.strip()) and attrs("html")[0].get("lang", "").lower().startswith("en")


def headings():
    levels = [int(t[1]) for t, _ in page.tags if re.fullmatch(r"h[1-6]", t)]
    return len(levels) == 2 and levels == [1, 2]


def right_input():
    return problems() == [] and problems(email="  a.b+c@mail.example.org ") == [] and problems(password="a b c d e 1") == []


def names():
    return problems(name="   ") == ["name"] and problems(name="") == ["name"]


def emails():
    wrong = ["ann", "@example.com", "ann@", "ann@example", "ann@.com", "ann@example.", "a@b@c.de", "an n@example.com", "ann@exa mple.com"]
    return all(problems(email=email) == ["email"] for email in wrong)


def passwords():
    return problems(password="abcdefgh1") == ["password"] and problems(password="abcdefghijkl") == ["password"] and sorted(problems(name="", email="", password="")) == ["email", "name", "password"]


for check in (labels, errors_are_read_out, hint_contrast, button_contrast, fits_a_phone, not_too_wide, title_and_language, headings,
              right_input, names, emails, passwords):
    try:
        good = check()
    except Exception:
        good = False
    print("CHECK", check.__name__, "ok" if good else "fail")
