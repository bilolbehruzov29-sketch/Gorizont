"""Extract translatable strings and compile en/tg catalogs without system gettext.

Source language is Russian. Translations live in locale/src/translations.tsv (ru<TAB>en<TAB>tg).
"""
import re
from pathlib import Path

import polib
from django.conf import settings
from django.core.management.base import BaseCommand

TEMPLATE_RE = re.compile(r'{%\s*trans\s+"((?:[^"\\]|\\.)*)"|{%\s*trans\s+\'((?:[^\'\\]|\\.)*)\'')
BLOCK_RE = re.compile(r"{%\s*blocktrans(?:late)?(?![^%]*\bcount\b)[^%]*%}(.*?){%\s*endblocktrans(?:late)?\s*%}", re.S)
VAR_RE = re.compile(r"{{\s*(\w+)\s*}}")
PY_RE = re.compile(r'(?<![\w.])_\(\s*"((?:[^"\\]|\\.)*)"\s*\)|gettext(?:_lazy)?\(\s*"((?:[^"\\]|\\.)*)"')
PLURALS = {
    ("{{ counter }} результат", "{{ counter }} результатов"): {
        "en": ("%(counter)s result", "%(counter)s results"), "tg": ("%(counter)s натиҷа", "%(counter)s натиҷа")},
}
TARGETS = ("en", "tg")


class Command(BaseCommand):
    help = "Build locale/<lang>/LC_MESSAGES/django.(po|mo) for en and tg from locale/src/translations.tsv"

    def handle(self, *args, **opts):
        base = Path(settings.BASE_DIR)
        found = {}  # msgid -> is_template
        for p in base.glob("templates/**/*.html"):
            text = p.read_text(encoding="utf-8")
            for m in TEMPLATE_RE.finditer(text):
                found.setdefault(m.group(1) or m.group(2), True)
            for m in BLOCK_RE.finditer(text):
                if "{% plural" in m.group(1):
                    continue
                # Django's blocktrans msgid: {{ var }} -> %(var)s and literal % -> %%
                found.setdefault(VAR_RE.sub(r"%(\1)s", m.group(1).replace("%", "%%")), False)
        for p in list(base.glob("apps/**/*.py")) + [base / "config/settings/base.py"]:
            if "migrations" in p.parts or "tests" in p.parts:
                continue
            for m in PY_RE.finditer(p.read_text(encoding="utf-8")):
                found.setdefault(m.group(1) or m.group(2), False)
        table = {}
        for line in (base / "locale/src/translations.tsv").read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            ru, en, tg = line.split("\t")
            table[ru] = {"en": en, "tg": tg}
        missing = sorted(s for s in found if s not in table)
        for lang in TARGETS:
            po = polib.POFile()
            po.metadata = {"Content-Type": "text/plain; charset=UTF-8", "Language": lang,
                           "Plural-Forms": "nplurals=2; plural=(n != 1);"}
            for msgid, is_template in sorted(found.items()):
                if msgid not in table:
                    continue
                msgstr = table[msgid][lang]
                if is_template and "%" in msgid:  # Django templatize escapes % in {% trans %}
                    msgid, msgstr = msgid.replace("%", "%%"), msgstr.replace("%", "%%")
                po.append(polib.POEntry(msgid=msgid, msgstr=msgstr))
            for (sing, plur), tr in PLURALS.items():
                po.append(polib.POEntry(msgid=sing.replace("{{ counter }}", "%(counter)s"), msgid_plural=plur.replace("{{ counter }}", "%(counter)s"),
                                        msgstr_plural={0: tr[lang][0], 1: tr[lang][1]}))
            out = base / "locale" / lang / "LC_MESSAGES"
            out.mkdir(parents=True, exist_ok=True)
            po.save(str(out / "django.po"))
            po.save_as_mofile(str(out / "django.mo"))
            self.stdout.write(f"{lang}: {len(po)} entries")
        if missing:
            self.stdout.write(self.style.WARNING(f"{len(missing)} strings without translation (shown in Russian):"))
            for s in missing:
                self.stdout.write(f"  {s}")
        else:
            self.stdout.write(self.style.SUCCESS("All strings translated."))
