"""Готовит стартовые корпуса и список источников для кнопки «Скачать корпус».

Стартовые корпуса встраиваются в программу (app/data/corpus/<язык>.txt.xz),
чтобы она работала сразу, без скачивания: примерно по 2,2 млн букв на язык
(минимум из SPEC.md, раздел 7). Кнопка «Скачать корпус» докачивает полный
список (около 10 млн букв на язык) в папку corpus/<язык>/.

Все тексты — общественное достояние, файлы лежат на GitHub (ссылки закреплены
за коммитами, поэтому содержимое не меняется):
  * EN — «Project Gutenberg Selections» из NLTK (public domain);
  * RU — романы XIX — начала XX века из собрания RussianNovels: только авторы,
    умершие до 1956 года, и книги, изданные до 1931 года;
  * HE — оригинальная проза из дампа Project Ben-Yehuda (все тексты дампа —
    общественное достояние).

Запуск из папки программы:  .venv/bin/python packaging/make_corpora.py
"""

from __future__ import annotations

import io
import json
import lzma
import re
import sys
import urllib.request
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.alphabets import make_alphabet  # noqa: E402
from app.core.normalize import letters_count  # noqa: E402

DOWNLOADS = ROOT / "build" / "corpora"
TARGET = ROOT / "app" / "data" / "corpus"
STARTER_LETTERS = 2_200_000

NLTK_GUTENBERG = ("https://raw.githubusercontent.com/nltk/nltk_data/"
                  "550b6625bcef1f2abff2ff770a5a0d272c9c6b2a/packages/corpora/gutenberg.zip")
RU_BASE = ("https://raw.githubusercontent.com/JoannaBy/RussianNovels/"
           "0398a127fecf9b0a113ded163658f9c112c83ec5/corpus/")
HE_BASE = ("https://raw.githubusercontent.com/projectbenyehuda/public_domain_dump/"
           "5e4277fead7b565f32cc4b352abd3565023a77d8/txt_stripped")

EN_STARTER = ["austen-emma.txt", "melville-moby_dick.txt", "chesterton-thursday.txt",
              "austen-persuasion.txt", "chesterton-brown.txt", "edgeworth-parents.txt",
              "austen-sense.txt", "chesterton-ball.txt", "carroll-alice.txt"]
# Порядок — по одному роману от автора по кругу, чтобы стартовый корпус был разнообразным.
RU_WORKS = [
    ("Tolstoi_AnnaKarenina.txt", "Л. Толстой. Анна Каренина"),
    ("Dostoyevsky_PrestupleniyeINakazaniye.txt", "Ф. Достоевский. Преступление и наказание"),
    ("Turgenev_OttsyIDeti.txt", "И. Тургенев. Отцы и дети"),
    ("Gogol_Mertvye.txt", "Н. Гоголь. Мёртвые души"),
    ("Chekhov_Dama.txt", "А. Чехов. Дама с собачкой и другие рассказы"),
    ("Pushkin_CapitanskaaDochka.txt", "А. Пушкин. Капитанская дочка"),
    ("Gorky_FomaGordeev.txt", "М. Горький. Фома Гордеев"),
    ("Sologub_MelkijBes.txt", "Ф. Сологуб. Мелкий бес"),
    ("Tolstoi_VoynaIMir1.txt", "Л. Толстой. Война и мир, том 1"),
    ("Dostoyevski_Idiot.txt", "Ф. Достоевский. Идиот"),
    ("Turgenev_DvoryanskoyeGnezdo.txt", "И. Тургенев. Дворянское гнездо"),
    ("Gogol_Taras.txt", "Н. Гоголь. Тарас Бульба"),
    ("Pushkin_Dubrovsky.txt", "А. Пушкин. Дубровский"),
    ("Gorky_Mat.txt", "М. Горький. Мать"),
    ("Tolstoi_VoynaIMir2.txt", "Л. Толстой. Война и мир, том 2"),
    ("Dostoyevski_Biesy.txt", "Ф. Достоевский. Бесы"),
    ("Turgenev_Nov.txt", "И. Тургенев. Новь"),
    ("Tolstoi_VoynaIMir3.txt", "Л. Толстой. Война и мир, том 3"),
    ("Dostoyevsky_Karamazow1.txt", "Ф. Достоевский. Братья Карамазовы, часть 1"),
    ("Turgenev_Dym.txt", "И. Тургенев. Дым"),
    ("Tolstoi_VoynaIMir4.txt", "Л. Толстой. Война и мир, том 4"),
    ("Dostoyevsky_Karamazow2.txt", "Ф. Достоевский. Братья Карамазовы, часть 2"),
    ("Tolstoi_Voskreseniye.txt", "Л. Толстой. Воскресение"),
    ("Dostoyevsky_Karamazow3.txt", "Ф. Достоевский. Братья Карамазовы, часть 3"),
    ("Dostoyevsky_Karamazow4.txt", "Ф. Достоевский. Братья Карамазовы, часть 4"),
    ("Sologub_TjazolyjeSny.txt", "Ф. Сологуб. Тяжёлые сны"),
    ("Gippius_Roman-Tzarevich.txt", "З. Гиппиус. Роман-царевич"),
]
LICENSES = {
    "en": "Public domain (Project Gutenberg Selections, NLTK)",
    "ru": "Общественное достояние (авторы умерли до 1956 г.; собрание RussianNovels)",
    "he": "Public domain (Project Ben-Yehuda volunteers, benyehuda.org)",
}


def fetch(url: str) -> bytes:
    """Скачивает файл (с кешем в build/corpora)."""
    cached = DOWNLOADS / re.sub(r"[^A-Za-z0-9._-]+", "_", url.split("://", 1)[1])[-180:]
    if cached.exists():
        return cached.read_bytes()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as response:
                data = response.read()
            break
        except OSError:
            if attempt == 2:
                raise
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(data)
    return data


def light_clean(text: str, lang: str) -> str:
    """Оставляет буквы языка, цифры и разрывы между словами (для компактности).

    Окончательная очистка (Ё, Ъ, пробел-символ, цифры) делается в программе
    по настройкам, поэтому здесь ничего из этого не теряется.
    """
    if lang == "he":
        pattern = r"[^א-ת0-9]+"
    elif lang == "ru":
        pattern = r"[^А-Яа-яЁё0-9]+"
    else:
        pattern = r"[^A-Za-z0-9]+"
    return re.sub(pattern, " ", text).strip().lower()


def documents(lang: str) -> list[tuple[str, str, str]]:
    """(название, url, текст) в порядке для стартового корпуса."""
    if lang == "en":
        archive = zipfile.ZipFile(io.BytesIO(fetch(NLTK_GUTENBERG)))
        result = []
        for name in EN_STARTER:
            text = archive.read(f"gutenberg/{name}").decode("utf-8", errors="replace")
            title = text.splitlines()[0].strip("[] ")
            result.append((title, NLTK_GUTENBERG, text))
        return result
    if lang == "ru":
        return [(title, RU_BASE + name, fetch(RU_BASE + name).decode("utf-8", errors="replace"))
                for name, title in RU_WORKS]
    works = json.loads((ROOT / "packaging" / "he_works.json").read_text(encoding="utf-8"))
    by_author = defaultdict(list)
    for work in works:
        by_author[work["author"]].append(work)
    ordered = []                       # по кругу: сначала по одной работе каждого автора
    while any(by_author.values()):
        for author in list(by_author):
            if by_author[author]:
                ordered.append(by_author[author].pop(0))
    return [(f"{w['author'].strip()} — {w['title']}", HE_BASE + w["path"] + ".txt",
             fetch(HE_BASE + w["path"] + ".txt").decode("utf-8", errors="replace"))
            for w in ordered]


def main() -> int:
    TARGET.mkdir(parents=True, exist_ok=True)
    sources_md = ["# Стартовые корпуса «ШифроКузни»", "",
                  "Тексты встроены в программу, чтобы она работала сразу. Все они —",
                  "общественное достояние. Полный список для кнопки «Скачать корпус»",
                  "(около 10 млн букв на язык) — в настройке corpus.sources.", ""]
    download_list = []
    for lang in ("en", "ru", "he"):
        alphabet = make_alphabet(lang)
        docs = documents(lang)
        starter, letters, used = [], 0, []
        for title, url, text in docs:
            if letters < STARTER_LETTERS:
                cleaned = light_clean(text, lang)
                starter.append(cleaned)
                letters += letters_count(cleaned, alphabet)
                used.append(title)
        data = lzma.compress("\n".join(starter).encode("utf-8"), preset=9 | lzma.PRESET_EXTREME)
        (TARGET / f"{lang}.txt.xz").write_bytes(data)
        print(f"{lang}: {letters:,} букв из {len(used)} текстов, {len(data) / 2**20:.2f} МБ")
        sources_md += [f"## {lang.upper()} — {letters:,} букв".replace(",", " "), "",
                       f"Лицензия: {LICENSES[lang]}", ""] + [f"- {t}" for t in used] + [""]
        if lang == "en":
            download_list.append({"url": NLTK_GUTENBERG, "lang": "en", "license": LICENSES["en"],
                                  "title": "Project Gutenberg Selections (18 книг, архив)"})
        else:
            download_list += [{"url": url, "lang": lang, "license": LICENSES[lang], "title": title}
                              for title, url, _ in docs]
    (TARGET / "SOURCES.md").write_text("\n".join(sources_md), encoding="utf-8")

    defaults_path = ROOT / "app" / "config" / "defaults.json"
    defaults = json.loads(defaults_path.read_text(encoding="utf-8"))
    defaults["corpus"]["sources"] = download_list
    defaults_path.write_text(json.dumps(defaults, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Источников для «Скачать корпус»: {len(download_list)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
