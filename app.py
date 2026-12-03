"""Gestion de dépôt – palettes d'eau.

Lancement sur le PC :  lancer.bat   —   version en ligne : Streamlit Community Cloud (voir README).
L'interface est la page « composant/index.html » ; ce script la sert, la protège par mot de passe
et enregistre les données dans Google Drive.
"""

from __future__ import annotations

import hmac
import json
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import connexions
import courriel
import drive
import historique
import imprimante
import lecteur
import scanner
import stockage

BASE = Path(__file__).parent
st.set_page_config(page_title="FabLog", page_icon="💧", layout="wide")

# --- Mot de passe (version en ligne) ---------------------------------------------
MDP = drive.secret("mot_de_passe")
if MDP and not st.session_state.get("autorise"):
    st.title("💧 FabLog")
    saisie = st.text_input("Mot de passe", type="password")
    if saisie:
        if hmac.compare_digest(saisie.encode(), str(MDP).encode()):
            st.session_state.autorise = True
            st.rerun()
        st.error("Mot de passe incorrect.")
    st.stop()


def cle_api() -> str:
    cle = drive.secret("anthropic_api_key")
    if cle:
        return str(cle)
    cfg = BASE / "config.json"
    if cfg.exists():
        return json.loads(cfg.read_text(encoding="utf-8-sig")).get("anthropic_api_key", "")
    return ""


def reglage(nom: str) -> str:
    """Valeur des secrets Streamlit (en ligne), ou de secrets_streamlit.toml sur le PC."""
    m = drive.secret(nom)
    if m:
        return str(m)
    f = BASE / "secrets_streamlit.toml"
    if f.exists():
        import tomllib

        try:
            v = tomllib.loads(f.read_text(encoding="utf-8-sig")).get(nom, "")
            return "" if str(v).startswith("CHOISISSEZ") else str(v)
        except Exception:
            return ""
    return ""


def mdp_admin() -> str:
    """Mot de passe de « Gestion des données »."""
    return reglage("mot_de_passe_admin")


MAIL_ADMIN = "conphlo@gmail.com"  # adresse par défaut ; peut être remplacée par « mail_admin » dans les secrets


def mail_admin() -> str:
    """Adresse de l'administrateur qui reçoit les infos et bugs signalés depuis l'application :
    celle choisie dans « Gestion des données » (réglage adminMail), sinon les secrets, sinon l'adresse par défaut."""
    choisie = str(((st.session_state.get("donnees") or {}).get("settings") or {}).get("adminMail") or "").strip()
    return choisie or reglage("mail_admin") or MAIL_ADMIN


def adresse_ip() -> str:
    """Adresse IP du poste (derrière un proxy, la première de X-Forwarded-For)."""
    try:
        fwd = str(st.context.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        return fwd or str(st.context.ip_address or "ce PC (localhost)")  # Streamlit ne donne pas l'IP d'un accès local
    except Exception:
        return ""


def config_mail() -> dict:
    return {
        "utilisateur": reglage("smtp_utilisateur"),
        "mot_de_passe": reglage("smtp_mot_de_passe").replace(" ", ""),  # Google l'affiche par groupes de 4
        "hote": reglage("smtp_hote"),
        "port": reglage("smtp_port"),
    }


# --- Pleine page : la page du dépôt occupe toute la fenêtre ------------------------
st.markdown(
    """<style>
    header[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"], footer {display:none !important}
    .block-container, [data-testid="stMainBlockContainer"] {padding:0 !important; max-width:100% !important}
    [data-testid="stAppViewContainer"] {overflow:hidden}
    iframe {position:fixed !important; inset:0; width:100vw !important; height:100vh !important; height:100dvh !important; border:0; z-index:1000}
    </style>""",
    unsafe_allow_html=True,
)

ss = st.session_state
if "donnees" not in ss:
    try:
        with st.spinner("Chargement du dépôt depuis Google Drive…"):
            ss.donnees = stockage.charger()
    except drive.DriveError as e:
        st.error(str(e))
        st.stop()
    ss.rev, ss.ack, ss.ocr, ss.erreur, ss.dernier, ss.admin, ss.mail = 1, None, None, None, None, None, None

_cm = config_mail()
etat_mail = {"configured": bool(_cm["utilisateur"] and _cm["mot_de_passe"]), "from": _cm["utilisateur"], "res": ss.get("mail")}
depot = components.declare_component("depot", path=str(BASE / "composant"))
msg = depot(data=ss.donnees, rev=ss.rev, ack=ss.get("ack"), ocr=ss.get("ocr"), error=ss.get("erreur"), admin=ss.get("admin"), mail=etat_mail,
            scan={"available": scanner.DISPONIBLE, "res": ss.get("scan")},
            imp={"available": imprimante.DISPONIBLE, "res": ss.get("imp")}, journal=ss.get("journal"), histo=ss.get("histo"), key="depot", default=None)

# --- Messages envoyés par la page ---------------------------------------------------
if isinstance(msg, dict) and msg.get("id") and msg["id"] != ss.dernier:
    ss.dernier = msg["id"]
    genre = msg.get("kind")
    ss.scan = None  # l'image numérisée n'est envoyée qu'une fois à la page
    try:
        if genre == "ops":
            ss.donnees = stockage.appliquer(msg.get("ops") or [])
            ss.rev += 1
        elif genre == "sync":
            nouveau = stockage.charger()
            if nouveau != ss.donnees:
                ss.donnees = nouveau
                ss.rev += 1
        elif genre == "admin":
            attendu = mdp_admin()
            if not attendu or attendu.startswith("CHOISISSEZ"):
                ss.admin = {"id": msg["id"], "ok": False, "msg": "Aucun mot de passe n'est défini pour la gestion des données (voir README)."}
            else:
                ok = hmac.compare_digest(str(msg.get("pwd", "")).encode(), attendu.encode())
                ss.admin = {"id": msg["id"], "ok": ok, "msg": "" if ok else "Mot de passe incorrect."}
        elif genre == "connexion":
            # Ouverture de l'application : notée une fois par session dans le journal des connexions
            if not ss.get("connexion_notee"):
                ss.connexion_notee = True
                try:
                    ua = str(st.context.headers.get("User-Agent") or "")
                except Exception:
                    ua = ""
                ip = adresse_ip()
                entree = {"nom": str(msg.get("name") or "").strip(), "ip": ip, "nav": connexions.navigateur(ua),
                          "site": "en ligne" if drive.en_ligne() else "PC local"}
                ip_poste = ""
                if not drive.en_ligne():
                    if ip.startswith("ce PC") or ip in ("127.0.0.1", "::1"):
                        # Ouvert sur le PC qui fait tourner FabLog : sa session Windows est celle du serveur
                        import socket
                        entree["win"] = connexions.session_windows()
                        entree["poste"] = socket.gethostname().upper()
                    else:
                        ip_poste = ip  # autre PC du réseau : son nom est cherché d'après son adresse IP
                connexions.noter(entree, ip_poste)
        elif genre == "journal":
            # Lecture du journal : réservée à « Gestion des données » (mot de passe déjà vérifié dans cette session)
            if (ss.get("admin") or {}).get("ok"):
                try:
                    ss.journal = {"id": msg["id"], "ok": True, "entries": connexions.lire()[-1000:]}
                except Exception as e:
                    ss.journal = {"id": msg["id"], "ok": False, "msg": f"Lecture du journal impossible : {e}"}
            else:
                ss.journal = {"id": msg["id"], "ok": False, "msg": "Accès refusé : ouvrez d'abord la gestion des données."}
        elif genre in ("histo_save", "histo_site", "histo_done", "histo_days", "histo_day"):
            # Historique des chargements (Tri des chargements), gardé dans Google Drive pour tous les postes
            try:
                if genre == "histo_save":
                    ss.histo = {"id": msg["id"], "ok": True, "saved": historique.enregistrer(msg.get("ships") or [])}
                elif genre == "histo_site":
                    historique.choisir_site(str(msg.get("no") or ""), str(msg.get("site") or ""), msg.get("alloc"), str(msg.get("op") or ""))
                    ss.histo = {"id": msg["id"], "ok": True}
                elif genre == "histo_done":
                    s = historique.realise(str(msg.get("no") or ""), str(msg.get("site") or ""), msg.get("pal") or 0,
                                           str(msg.get("op") or ""), str(msg.get("ref") or ""))
                    ss.histo = {"id": msg["id"], "ok": True, "ship": s}
                elif genre == "histo_days":
                    ss.histo = {"id": msg["id"], "ok": True, "days": historique.jours()}
                else:
                    ss.histo = {"id": msg["id"], "ok": True, "day": str(msg.get("day") or ""), "ships": historique.jour(str(msg.get("day") or ""))}
            except Exception as e:
                ss.histo = {"id": msg["id"], "ok": False, "msg": f"Historique des chargements indisponible : {e}"}
        elif genre == "mail":
            try:
                dest = courriel.envoyer(config_mail(), msg.get("to", ""), msg.get("subject", ""), msg.get("text", ""), msg.get("file") or {},
                                        str(msg.get("html") or ""))
                ss.mail = {"id": msg["id"], "ok": True, "msg": "E-mail envoyé à " + ", ".join(dest) + "."}
            except courriel.CourrielError as e:
                ss.mail = {"id": msg["id"], "ok": False, "msg": str(e)}
        elif genre == "rapport":
            # Info ou bug signalé par un utilisateur : toujours envoyé à l'administrateur (adresse fixée ici, pas par la page)
            try:
                courriel.envoyer(config_mail(), mail_admin(), str(msg.get("subject", ""))[:200], str(msg.get("text", ""))[:8000], None)
                ss.mail = {"id": msg["id"], "ok": True, "msg": "Merci ! Votre message a été envoyé à l'administrateur."}
            except courriel.CourrielError as e:
                ss.mail = {"id": msg["id"], "ok": False, "msg": str(e)}
        elif genre == "scan":
            try:
                img = scanner.numeriser()
                ss.scan = {"id": msg["id"], "ok": True, "image": img} if img else {"id": msg["id"], "ok": False, "cancelled": True}
            except scanner.ScanError as e:
                ss.scan = {"id": msg["id"], "ok": False, "msg": str(e)}
        elif genre == "print":
            try:
                nom = imprimante.imprimer_xlsx((msg.get("file") or {}).get("data", ""), msg.get("title", ""), msg.get("infos") or [])
                ss.imp = {"id": msg["id"], "ok": True, "msg": f"Liste envoyée à l'imprimante {nom}." if nom else "Liste envoyée à l'imprimante."}
            except imprimante.ImpressionError as e:
                ss.imp = {"id": msg["id"], "ok": False, "msg": str(e)}
        elif genre == "ocr":
            try:
                ss.ocr = {"id": msg["id"], "result": lecteur.lire_json(msg.get("prompt", ""), msg.get("images") or [], cle_api())}
            except lecteur.LectureError as e:
                ss.ocr = {"id": msg["id"], "error": {"code": "server", "msg": str(e)}}
    except Exception as e:  # Drive injoignable : la page revient aux dernières données enregistrées
        ss.erreur = {"id": msg["id"], "msg": f"Enregistrement dans Google Drive impossible : {e}"}
        try:
            ss.donnees = stockage.charger()
        except Exception:
            pass
        ss.rev += 1
    ss.ack = msg["id"]
    st.rerun()
