"""Journal des connexions : chaque ouverture de l'application est notée (date, nom de l'opérateur s'il
est connu sur le poste, adresse IP, navigateur). Le journal est rangé à part des données du dépôt, dans
Google Drive (fichier « journal_connexions.json »), et seuls les 2000 derniers passages sont gardés."""

from __future__ import annotations

import re
import threading
import time

import drive

FICHIER = "journal_connexions.json"
MAX = 2000
_VERROU = threading.Lock()


def navigateur(ua: str) -> str:
    """Résumé lisible de l'agent utilisateur : « Edge · Windows », « Chrome · Android »…"""
    ua = ua or ""
    nav = next((n for motif, n in ((r"Edg/", "Edge"), (r"OPR/|Opera", "Opera"), (r"Firefox/", "Firefox"),
                                   (r"Chrome/", "Chrome"), (r"Safari/", "Safari")) if re.search(motif, ua)), "")
    os_ = next((n for motif, n in ((r"Windows", "Windows"), (r"Android", "Android"), (r"iPhone|iPad", "iOS"),
                                   (r"Mac OS X", "macOS"), (r"Linux", "Linux")) if re.search(motif, ua)), "")
    return " · ".join(x for x in (nav, os_) if x) or ua[:60]


def lire() -> list[dict]:
    d = drive.read_json(FICHIER) or {}
    return list(d.get("entries") or [])


def noter(entree: dict) -> None:
    """Ajoute un passage au journal (en arrière-plan : n'attend pas Google Drive)."""
    e = {"ts": int(time.time() * 1000), **{k: str(v)[:120] for k, v in entree.items() if v not in (None, "")}}

    def _ecrire():
        with _VERROU:
            try:
                L = lire()
                L.append(e)
                drive.write_json(FICHIER, {"entries": L[-MAX:]})
            except Exception:
                pass  # le journal ne doit jamais bloquer l'application

    threading.Thread(target=_ecrire, daemon=True).start()
