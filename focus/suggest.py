"""Sugerencias para clasificar más rápido: lo que casi todo el mundo pondría.

Una lista de serie con webs y apps conocidas y la categoría que les toca a un
estudiante. Solo sugiere (productivo, neutral o distracción): nunca prohíbe por
su cuenta, y lo que ya tiene regla en config.yaml no pasa por aquí.

También sabe cuál es el «dominio entero» de una web (mail.google.com →
google.com), para clasificar de una vez todas sus subwebs.
"""

from __future__ import annotations

from .models import Category

P, N, D = Category.PRODUCTIVE, Category.NEUTRAL, Category.DISTRACTING

# Webs: el dominio y todo lo que cuelga de él (www., m., es.…).
DOMAINS: dict[str, Category] = {
    # Estudiar y programar
    "github.com": P,
    "gitlab.com": P,
    "stackoverflow.com": P,
    "stackexchange.com": P,
    "python.org": P,
    "developer.mozilla.org": P,
    "w3schools.com": P,
    "geeksforgeeks.org": P,
    "readthedocs.io": P,
    "pypi.org": P,
    "npmjs.com": P,
    "rust-lang.org": P,
    "docs.rs": P,
    "kaggle.com": P,
    "leetcode.com": P,
    "codewars.com": P,
    "hackerrank.com": P,
    "exercism.org": P,
    "replit.com": P,
    "codepen.io": P,
    "overleaf.com": P,
    "wolframalpha.com": P,
    "desmos.com": P,
    "geogebra.org": P,
    "symbolab.com": P,
    "khanacademy.org": P,
    "coursera.org": P,
    "edx.org": P,
    "udemy.com": P,
    "brilliant.org": P,
    "duolingo.com": P,
    "ankiweb.net": P,
    "quizlet.com": P,
    "notion.so": P,
    "notion.site": P,
    "obsidian.md": P,
    "docs.google.com": P,
    "drive.google.com": P,
    "classroom.google.com": P,
    "scholar.google.com": P,
    "translate.google.com": P,
    "deepl.com": P,
    "office.com": P,
    "onedrive.live.com": P,
    "canva.com": P,
    "figma.com": P,
    "arxiv.org": P,
    "jstor.org": P,
    "sciencedirect.com": P,
    "researchgate.net": P,
    "rae.es": P,
    "wordreference.com": P,
    "linguee.es": P,
    "claude.ai": P,
    "chatgpt.com": P,
    "chat.openai.com": P,
    "gemini.google.com": P,
    "perplexity.ai": P,
    "moodle.org": P,
    "blackboard.com": P,
    "instructure.com": P,
    # Ni suma ni resta
    "google.com": N,
    "google.es": N,
    "bing.com": N,
    "duckduckgo.com": N,
    "wikipedia.org": N,
    "wikimedia.org": N,
    "mail.google.com": N,
    "gmail.com": N,
    "outlook.com": N,
    "outlook.live.com": N,
    "proton.me": N,
    "calendar.google.com": N,
    "maps.google.com": N,
    "web.whatsapp.com": N,
    "web.telegram.org": N,
    "linkedin.com": N,
    "amazon.es": N,
    "amazon.com": N,
    "aliexpress.com": N,
    "wallapop.com": N,
    "paypal.com": N,
    "localhost": N,
    "127.0.0.1": N,
    "open.spotify.com": N,
    "music.youtube.com": N,
    # Distracción
    "youtube.com": D,
    "youtu.be": D,
    "reddit.com": D,
    "twitter.com": D,
    "x.com": D,
    "instagram.com": D,
    "facebook.com": D,
    "tiktok.com": D,
    "twitch.tv": D,
    "kick.com": D,
    "netflix.com": D,
    "primevideo.com": D,
    "disneyplus.com": D,
    "max.com": D,
    "hbomax.com": D,
    "movistarplus.es": D,
    "atresplayer.com": D,
    "rtve.es": D,
    "crunchyroll.com": D,
    "9gag.com": D,
    "pinterest.com": D,
    "pinterest.es": D,
    "tumblr.com": D,
    "threads.net": D,
    "bsky.app": D,
    "discord.com": D,
    "steampowered.com": D,
    "steamcommunity.com": D,
    "epicgames.com": D,
    "chess.com": D,
    "lichess.org": D,
    "roblox.com": D,
    "miniclip.com": D,
    "poki.com": D,
    "marca.com": D,
    "as.com": D,
    "mundodeportivo.com": D,
    "sport.es": D,
    "elpais.com": D,
    "elmundo.es": D,
    "20minutos.es": D,
    "eldiario.es": D,
    "abc.es": D,
    "lavanguardia.com": D,
    "forocoches.com": D,
    "meneame.net": D,
    "imgur.com": D,
    "shein.com": D,
    "temu.com": D,
}

# Apps: un trozo de su nombre estable (en minúsculas) y su categoría. Gana el primero que encaje.
APPS: tuple[tuple[str, Category], ...] = (
    # Del móvil: por su paquete de Android
    ("youtube.music", N),
    ("com.google.android.youtube", D),
    ("com.instagram.", D),
    ("com.zhiliaoapp.musically", D),
    ("com.ss.android.ugc.trill", D),
    ("com.facebook.katana", D),
    ("com.facebook.lite", D),
    ("com.twitter.android", D),
    ("com.snapchat.", D),
    ("com.reddit.", D),
    ("com.pinterest", D),
    ("com.bereal.", D),
    ("tv.twitch.", D),
    ("com.kick.", D),
    ("com.netflix.", D),
    ("com.amazon.avod.", D),
    ("com.disney.", D),
    ("com.crunchyroll.", D),
    ("com.king.", D),
    ("com.supercell.", D),
    ("com.roblox.", D),
    ("com.mojang.", D),
    ("com.dts.freefire", D),
    ("com.miniclip.", D),
    ("com.chess", D),
    ("org.lichess.", D),
    ("com.zzkko", D),
    ("com.einnovation.temu", D),
    ("com.google.android.apps.docs", P),
    ("com.google.android.apps.classroom", P),
    ("com.google.android.calendar", N),
    ("com.duolingo", P),
    ("com.anthropic.claude", P),
    ("com.openai.chatgpt", P),
    ("notion.id", P),
    ("com.moodle.", P),
    ("com.android.chrome", N),
    ("com.google.android.gm", N),
    ("com.google.android.apps.", N),
    ("com.facebook.orca", N),
    ("com.android.vending", N),
    ("com.miui.", N),
    ("com.xiaomi.", N),
    # Distracción
    ("steam", D),
    ("discord", D),
    ("lutris", D),
    ("heroic", D),
    ("minecraft", D),
    ("prismlauncher", D),
    ("retroarch", D),
    ("supertux", D),
    ("org.gnome.chess", D),
    ("aisleriot", D),
    ("mahjongg", D),
    ("org.gnome.mines", D),
    ("sudoku", D),
    ("stremio", D),
    ("popcorn", D),
    # Estudiar y programar
    ("code", P),
    ("vscodium", P),
    ("jetbrains", P),
    ("pycharm", P),
    ("intellij", P),
    ("android-studio", P),
    ("sublime", P),
    ("zed", P),
    ("neovim", P),
    ("emacs", P),
    ("gedit", P),
    ("texteditor", P),
    ("gnome-text-editor", P),
    ("terminal", P),
    ("ptyxis", P),
    ("console", P),
    ("kitty", P),
    ("alacritty", P),
    ("wezterm", P),
    ("tilix", P),
    ("libreoffice", P),
    ("onlyoffice", P),
    ("papers", P),
    ("evince", P),
    ("okular", P),
    ("xournal", P),
    ("rnote", P),
    ("obsidian", P),
    ("logseq", P),
    ("joplin", P),
    ("anki", P),
    ("zotero", P),
    ("texstudio", P),
    ("setzer", P),
    ("geogebra", P),
    ("octave", P),
    ("rstudio", P),
    ("jupyter", P),
    ("spyder", P),
    ("thonny", P),
    ("dbeaver", P),
    ("postman", P),
    ("gnome-boxes", P),
    ("virtualbox", P),
    ("inkscape", P),
    ("freecad", P),
    ("kicad", P),
    ("arduino", P),
    # Ni suma ni resta
    ("nautilus", N),
    ("files", N),
    ("settings", N),
    ("control-center", N),
    ("calculator", N),
    ("calendar", N),
    ("clocks", N),
    ("weather", N),
    ("software", N),
    ("extension", N),
    ("tweaks", N),
    ("disk", N),
    ("system-monitor", N),
    ("baobab", N),
    ("loupe", N),
    ("eog", N),
    ("shotwell", N),
    ("gimp", N),
    ("krita", N),
    ("blender", N),
    ("kdenlive", N),
    ("obs", N),
    ("spotify", N),
    ("rhythmbox", N),
    ("telegram", N),
    ("whatsapp", N),
    ("signal", N),
    ("thunderbird", N),
    ("evolution", N),
    ("geary", N),
    ("keepass", N),
    ("bitwarden", N),
    ("transmission", N),
    ("vlc", N),
    ("totem", N),
    ("showtime", N),
    ("mpv", N),
)

# Segundos niveles que no son de nadie (co.uk, com.es…): ahí el dominio entero tiene tres partes.
_SHARED_SECOND_LEVEL = {
    "co", "com", "org", "net", "edu", "gob", "gov", "ac", "nom", "es", "mil",
}


def base_domain(host: str) -> str:
    """El dominio entero: mail.google.com → google.com; www.bbc.co.uk → bbc.co.uk.

    Sin lista pública de sufijos (no hay dependencias): basta para lo que se usa
    a diario. Las IP y los nombres de una sola parte se quedan como están.
    """
    host = host.lower().rstrip(".")
    labels = host.split(".")
    if len(labels) <= 2 or all(part.isdigit() for part in labels):
        return host
    if len(labels[-1]) == 2 and labels[-2] in _SHARED_SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def suggest_domain(host: str) -> Category | None:
    """Lo que sugiere la lista para una web: gana lo más concreto (mail.google.com antes que google.com)."""
    host = host.lower().rstrip(".")
    labels = host.split(".")
    for i in range(len(labels)):
        candidate = ".".join(labels[i:])
        if candidate in DOMAINS:
            return DOMAINS[candidate]
    return None


def suggest_app(app: str) -> Category | None:
    """Lo que sugiere la lista para una app (por un trozo de su nombre estable)."""
    name = app.lower()
    for piece, category in APPS:
        if piece in name:
            return category
    return None


def suggest(kind: str, value: str) -> Category | None:
    return suggest_domain(value) if kind == "domain" else suggest_app(value)
