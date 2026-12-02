"""Historique des chargements : chaque shipment lu dans le PDF du « Tri des chargements » est gardé,
classé par jour de chargement prévu, avec son détail (produits, transporteur, destinataire, site choisi).
Rangé dans Google Drive (fichier « historique_chargements.json »), à part des données du stock.
Les jours de plus de 12 mois sont effacés automatiquement."""

from __future__ import annotations

import threading
import time
from datetime import date, timedelta

import drive

FICHIER = "historique_chargements.json"
JOURS_GARDES = 366
_VERROU = threading.Lock()


def _lire() -> dict:
    d = drive.read_json(FICHIER) or {}
    return dict(d.get("ship") or {})


def _ecrire(ship: dict) -> None:
    limite = (date.today() - timedelta(days=JOURS_GARDES)).isoformat()
    vieux = time.time() * 1000 - JOURS_GARDES * 86400000
    def garder(v: dict) -> bool:
        j = v.get("day") or "none"
        return (v.get("imp") or 0) >= vieux if j == "none" else j >= limite

    ship = {k: v for k, v in ship.items() if garder(v)}
    drive.write_json(FICHIER, {"ship": ship})


def _propre(s: dict) -> dict | None:
    no = str(s.get("no") or "").strip()[:40]
    if not no:
        return None
    txt = lambda v, n=200: str(v or "")[:n]
    liste = lambda v: [txt(x) for x in (v or [])][:10]
    mats = []
    for m in (s.get("mats") or [])[:200]:
        mats.append({"code": txt(m.get("code"), 40), "mat": txt(m.get("mat"), 40), "qty": m.get("qty") or 0,
                     "units": txt(m.get("units"), 30), "pal": m.get("pal") or 0})
    return {"no": no, "day": txt(s.get("day"), 10) or "none", "time": s.get("time"), "date": liste(s.get("date")),
            "outb": liste(s.get("outb")), "agent": liste(s.get("agent")), "shipto": liste(s.get("shipto")),
            "mats": mats, "total": s.get("total") or 0, "file": txt(s.get("file")), "imp": s.get("imp") or 0,
            "op": txt(s.get("op"), 60), "site": txt(s.get("site"), 20), "alloc": s.get("alloc") or None}


def enregistrer(shipments: list[dict]) -> int:
    """Ajoute ou met à jour les shipments d'un import. Le site déjà choisi est gardé si l'import n'en donne pas."""
    with _VERROU:
        ship = _lire()
        n = 0
        for s in shipments or []:
            p = _propre(s)
            if not p:
                continue
            ancien = ship.get(p["no"]) or {}
            if not p["site"] and ancien.get("site"):
                p["site"], p["alloc"], p["siteTs"], p["siteOp"] = ancien["site"], ancien.get("alloc"), ancien.get("siteTs"), ancien.get("siteOp")
                p["auto"] = ancien.get("auto", False)
            if ancien.get("done"):
                p["done"] = ancien["done"]
            ship[p["no"]] = p
            n += 1
        _ecrire(ship)
        return n


def choisir_site(no: str, site: str, alloc: dict | None, op: str) -> None:
    """Site de chargement choisi (« Charger en : ») pour un shipment déjà dans l'historique."""
    with _VERROU:
        ship = _lire()
        s = ship.get(str(no))
        if not s:
            return
        s.update({"site": str(site or "")[:20], "alloc": alloc or None, "siteTs": int(time.time() * 1000), "siteOp": str(op or "")[:60], "auto": False})
        _ecrire(ship)


def realise(no: str, site: str, pal: int, op: str, ref: str) -> dict | None:
    """Chargement lancé depuis la liste et sortie du stock confirmée sur un site.
    Noté dans « done ». Un shipment non attribué reçoit automatiquement ce site ; s'il avait déjà été
    attribué automatiquement à l'autre site, il passe à « Fab1+Fab2 »."""
    with _VERROU:
        ship = _lire()
        s = ship.get(str(no))
        if not s:
            return None
        site = str(site or "")[:20]
        maintenant = int(time.time() * 1000)
        s["done"] = (s.get("done") or [])[-20:] + [{"site": site, "ts": maintenant, "op": str(op or "")[:60], "pal": int(pal or 0), "ref": str(ref or "")[:80]}]
        actuel = s.get("site") or ""
        if not actuel:
            s.update({"site": site, "auto": True, "siteTs": maintenant, "siteOp": str(op or "")[:60]})
        elif s.get("auto") and actuel != site and "+" not in actuel:
            s.update({"site": "+".join(sorted({actuel, site})), "siteTs": maintenant})
        _ecrire(ship)
        return s


def jours() -> list[dict]:
    """Résumé par jour : nombre de shipments, palettes, shipments attribués par site."""
    r: dict[str, dict] = {}
    for s in _lire().values():
        j = r.setdefault(s.get("day") or "none", {"day": s.get("day") or "none", "n": 0, "pal": 0, "sites": {}})
        j["n"] += 1
        j["pal"] += s.get("total") or 0
        k = s.get("site") or "non attribué"
        j["sites"][k] = j["sites"].get(k, 0) + 1
    return sorted(r.values(), key=lambda j: ("0" if j["day"] == "none" else "1") + j["day"], reverse=True)


def jour(day: str) -> list[dict]:
    return sorted((s for s in _lire().values() if (s.get("day") or "none") == day), key=lambda s: (s.get("time") is None, s.get("time") or 0))
