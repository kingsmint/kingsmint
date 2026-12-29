"""Writes the pages of the questions on kingsmint.org into docs/, and their cards into the two main pages.

    uv run python web/build.py

The layout is in question.html and card.html, the look in docs/style.css, the shared texts in texts.toml, and each
question has its own file in questions/. A page in docs/ is never edited by hand: the next build overwrites it.
"""

import re
import tomllib
from pathlib import Path
from string import Template

HERE = Path(__file__).parent
DOCS = HERE.parent / "docs"
SITE = "https://kingsmint.org/"
LANGUAGES = ("en", "sk")
ON_MAIN_PAGE = 3  # questions with a picture there, the others are links under them


def pages() -> dict[Path, str]:
    """The text of each file in docs/ that is built from this directory."""
    texts = tomllib.loads((HERE / "texts.toml").read_text("utf-8"))
    questions = {p.stem: tomllib.loads(p.read_text("utf-8")) for p in (HERE / "questions").glob("*.toml")}
    questions = dict(sorted(questions.items(), key=lambda q: q[1]["order"]))
    template = Template((HERE / "question.html").read_text("utf-8"))
    card = Template((HERE / "card.html").read_text("utf-8").rstrip("\n"))
    out = {}

    for lang in LANGUAGES:
        text = texts[lang]
        up = "../" * (text["home"].count("/"))  # from the main page of the language to docs/

        def title(name):
            return re.sub("<.*?>", "", questions[name][lang]["question"])

        def cards(names, base, root):
            return [card.substitute(href=f"{base}{questions[n][lang]['slug']}/", root=root, lang=lang, film=questions[n]["film"],
                                    title=title(n), card=questions[n][lang]["card"], action=text["action"]) for n in names]

        def others(names, base):
            links = "".join(f'<a href="{base}{questions[n][lang]["slug"]}/">{title(n)}</a>' for n in names)
            return f'    <p class="more">{text["others"]}</p>\n    <p class="topics">{links}</p>'

        def answers(rows):
            return "\n".join(f"      <div><h3>{a}</h3><strong>{b}</strong><p>{c}</p></div>" for a, b, c in rows)

        def then(part):  # a second example, which only some questions have
            return "" if part is None else (f'\n  <section>\n    <h2>{part["title"]}</h2>\n    <p>{part["text"]}</p>\n    <div class="answers">\n'
                                            f'{answers(part["answers"])}\n    </div>\n    <p class="note">{part["note"]}</p>\n  </section>\n')

        for name, q in questions.items():
            root = "../" + up
            urls = {code: f"{SITE}{texts[code]['home']}{q[code]['slug']}/" for code in LANGUAGES}
            languages = "".join(
                f"<span>{code.upper()}</span>" if code == lang else
                f'<a href="{root}{texts[code]["home"]}{q[code]["slug"]}/" lang="{code}" hreflang="{code}">{code.upper()}</a>'
                for code in LANGUAGES)
            videos = card.substitute(text["videos_card"], href=f"../{text['videos']}/", root=root, lang=lang)
            rest = [n for n in questions if n != name and n not in q["related"]]
            out[DOCS / text["home"] / q[lang]["slug"] / "index.html"] = template.substitute(
                {**text, **q, **q[lang]}, lang=lang, root=root, title=title(name), languages=languages, poster=q["en"]["slug"],
                url=urls[lang], url_sk=urls["sk"], url_en=urls["en"],
                answers=answers(q[lang]["answers"]), then=then(q[lang].get("then")),
                list="\n".join(f"        <li><b>{a}</b> {b}</li>" for a, b in q[lang]["list"]),
                cards="\n".join([*cards(q["related"], "../", root), videos]), others=others(rest, "../"))

        main = DOCS / text["home"] / "index.html"
        names = list(questions)
        block = "\n".join(['    <div class="films">', *cards(names[:ON_MAIN_PAGE], "", up), "    </div>", others(names[ON_MAIN_PAGE:], "")])
        before, rest = main.read_text("utf-8").split("    <!-- questions: web/build.py -->\n")
        after = rest.split("    <!-- /questions -->\n")[1]
        out[main] = f"{before}    <!-- questions: web/build.py -->\n{block}\n    <!-- /questions -->\n{after}"
    return {path: together(page) for path, page in out.items()}


def together(page: str) -> str:
    """Keeps the parts of a sum such as 1 932 € on one line."""
    return re.sub(r"(?<=\d) (?=\d{3}(?!\d)|[€%])", "\N{NO-BREAK SPACE}", page)


if __name__ == "__main__":
    for path, page in pages().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, "utf-8", newline="\n")
        print(path.relative_to(DOCS.parent))
