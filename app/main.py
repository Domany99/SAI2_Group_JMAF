"""Streamlit-UI des Security-Tutors.

Start im Repo-Hauptordner:

    streamlit run app/main.py

Zwei Modi, Umgebungsvariable `MODE` (auch in `.env`):

- `MODE=llm` (Standard): Die Frage jeder Stufe kommt von LLM 1 über den Leak
  Guard, die Antwort bewertet LLM 2. Jeder Turn wird nach `logs/` geloggt.
  Der Ablauf steht in `core/session.py`, hier nur Anzeige, Ladezustand und
  Fehlermeldungen. Braucht eine gültige `.env` (API-Key) und VPN.
- `MODE=fixed`: Schritt 2, für Tests und als Notfall. Die Fragen sind die
  Expert:innen-Hints, die Testleitung bewertet per Knopf. Kein LLM, kein Log.

Die Stufen-Logik (`core/stages.py`) ist in beiden Modi dieselbe.

Umgebungsvariable HOOK=incident zeigt Stufe 0 (Vorfall-Hook), falls die Übung
einen `hook` hat. Standard ist HOOK=none.

Das Aussehen folgt dem Low-Fi-Prototyp "Mind the Gap" (Navy, Gelb,
Warnstreifen). Die Styles stehen in `CSS` unten, das Theme in
`.streamlit/config.toml`.

Nach der Einstufung führt ein Menübalken links zu drei Seiten (Issue #43):
Home (Dashboard mit Tagesaufgabe und Wochenkalender), Aufgaben (alle Übungskarten) und
Learning Journey (Prüfmuster und Verlauf). Die Learning Journey zeigt
bewusst Beispieldaten für Serie und Verlauf, das ist eine Limitation des
Prototyps (README, Entscheid "Learning Journey").
"""

from __future__ import annotations

import copy
import datetime as dt
import html
import os
import random
import sys
from pathlib import Path

# `streamlit run app/main.py` legt nur app/ in den Suchpfad. Für `import core`
# braucht es den Repo-Hauptordner.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import streamlit as st  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from core import logging as turn_log  # noqa: E402
from core import session  # noqa: E402
from core.config import ConfigError  # noqa: E402
from core.exercises import load_all  # noqa: E402
from core.llm import LLMError, get_config  # noqa: E402
from core.models import Exercise  # noqa: E402
from core.prior_knowledge import LEVELS, PriorKnowledge  # noqa: E402
from core.stages import LAST_STAGE, Outcome, Verdict, finish_hook, on_verdict, start  # noqa: E402

# MODE und HOOK dürfen auch in .env stehen. Echte Umgebungsvariablen haben Vorrang.
load_dotenv(REPO_ROOT / ".env", override=False)

MODES = ("llm", "fixed")
MODE_LABELS = {
    "llm": "Prototyp · Schritt 3 · Tutor und Grader mit LLM",
    "fixed": "Prototyp · Schritt 2 · fixe Fragen, ohne LLM",
}
MODE = os.environ.get("MODE", "llm").strip().lower()
HOOK = "incident" if os.environ.get("HOOK", "none").strip().lower() == "incident" else "none"
HOOK_ENABLED = HOOK == "incident"

VERDICT_BUTTONS = [
    (Verdict.RECOGNIZED, "Erkannt"),
    (Verdict.PARTIAL, "Teilweise"),
    (Verdict.NOT, "Nicht erkannt"),
]

NAVY = "#0b1726"
PANEL = "#0f1f33"
YELLOW = "#ffd21f"

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;700&family=Space+Grotesk:wght@500;700&display=swap');

html, body, .stApp, .stApp p, .stApp label, .stApp textarea, .stApp button {{
  font-family: Inter, system-ui, sans-serif;
}}
.stApp {{ background: #ffffff; color: {NAVY}; }}
header[data-testid="stHeader"] {{ display: none; }}
:root {{ --pad: clamp(16px, 3.5vw, 56px); }}
.block-container {{
  padding: 0 var(--pad) 64px !important; max-width: none !important; position: relative;
}}
h1, h2, h3 {{ font-family: 'Space Grotesk', system-ui, sans-serif !important; color: {NAVY}; letter-spacing: -0.01em; }}

/* Header und Warnstreifen */
.mtg-header {{
  display: flex; flex-wrap: wrap; align-items: center; gap: 24px;
  margin: 0 calc(-1 * var(--pad)); padding: 14px var(--pad); background: {NAVY}; color: #ffffff;
}}
.mtg-logo {{ display: flex; align-items: center; gap: 6px; }}
/* In der Übung führt ein Klick aufs Logo zur Übersicht. Der Streamlit-Knopf liegt
   unsichtbar über dem Logo im Header, sein Text bleibt für Screenreader lesbar. */
.st-key-logo_home {{ position: absolute; top: 24px; left: calc(var(--pad) - 6px); z-index: 20; width: auto !important; }}
.st-key-logo_home button {{
  width: 146px; min-height: 42px !important; height: 42px; padding: 0;
  background: transparent !important; border: 2px solid transparent !important; box-shadow: none !important;
  color: transparent !important; border-radius: 8px; cursor: pointer;
}}
.st-key-logo_home button:hover {{ border-color: {YELLOW} !important; }}
.st-key-logo_home button:focus-visible {{ outline: 3px solid {YELLOW}; outline-offset: 2px; }}
.st-key-logo_home button p {{ color: transparent !important; }}
.mtg-logo b {{ font-family: 'Space Grotesk', sans-serif; font-size: 18px; }}
.mtg-logo span {{
  font-family: 'JetBrains Mono', monospace; font-weight: 700; font-size: 15px;
  background: {YELLOW}; color: {NAVY}; padding: 2px 7px; border-radius: 5px;
}}
.mtg-header .mtg-lesson {{
  flex: 1 1 260px; display: flex; align-items: center; gap: 14px;
  font-family: 'JetBrains Mono', monospace; font-size: 13px; color: #c9d1dc;
}}
.mtg-progress {{ flex: 1; display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }}
.mtg-progress div {{ height: 8px; border-radius: 4px; background: #2a3a52; }}
.mtg-progress div.on {{ background: {YELLOW}; }}
.mtg-stripe {{
  height: 8px; margin: 0 calc(-1 * var(--pad)) clamp(16px, 2.5vw, 32px);
  background: repeating-linear-gradient(135deg, {YELLOW} 0 14px, {NAVY} 14px 28px);
}}

/* Kleine Labels in Monospace */
.mtg-label {{
  font-family: 'JetBrains Mono', monospace; font-size: 13px; font-weight: 700;
  letter-spacing: 0.06em; color: #4b5563; text-transform: uppercase;
}}
.mtg-label.yellow {{ color: {YELLOW}; }}

/* Linke Spalte: Szenario auf dunklem Grund */
.st-key-scenario {{
  background: {PANEL}; color: #ffffff; border-radius: 16px; padding: clamp(18px, 2.4vw, 32px);
}}
.st-key-scenario p, .st-key-scenario span, .st-key-scenario div {{ color: #e5e9ef; }}
.mtg-bubble {{
  max-width: 85%; padding: 10px 14px; border-radius: 12px 12px 12px 2px;
  border: 1px solid #3b4d66; font-size: 14px; line-height: 1.45; white-space: pre-line;
}}
.mtg-bubble .ai {{
  font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 700;
  color: {NAVY} !important; background: #c9d1dc; padding: 1px 6px; border-radius: 4px; margin-right: 6px;
}}
.mtg-placeholder {{ border-style: dashed; color: #c9d1dc; }}
.mtg-code {{ border: 1px solid #3b4d66; border-radius: 12px; overflow: hidden; }}
.mtg-code-bar {{
  display: flex; align-items: center; gap: 8px; padding: 10px 14px;
  background: {NAVY}; border-bottom: 1px solid #3b4d66;
  font-family: 'JetBrains Mono', monospace; font-size: 13px;
}}
.mtg-code-bar i {{ width: 10px; height: 10px; border-radius: 5px; background: #3b4d66; display: inline-block; flex-shrink: 0; }}
.mtg-code-bar .right {{ margin-left: auto; font-size: 12px; color: #c9d1dc; white-space: nowrap; }}
.mtg-code-body {{
  padding: 14px 16px; overflow-x: auto;
  font-family: 'JetBrains Mono', monospace; font-size: 13px; line-height: 1.7;
}}
.mtg-code-body div {{ display: flex; gap: 16px; min-height: 1.7em; }}
.mtg-code-body .n {{ flex: none; width: 22px; text-align: right; color: #8b9bb0 !important; }}
.mtg-code-body .t {{ white-space: pre; color: #e5e9ef; }}
/* Streamlit macht Scrollbalken global durchsichtig. Lange Codezeilen (z. B.
   beim Decoy und bei XSS) müssen aber sichtbar scrollbar sein. */
.mtg-code-body {{ scrollbar-width: auto; scrollbar-color: {YELLOW} {NAVY}; }}
.mtg-code-body::-webkit-scrollbar {{ height: 12px; }}
.mtg-code-body::-webkit-scrollbar-track {{ background: {NAVY}; }}
.mtg-code-body::-webkit-scrollbar-thumb {{ background: {YELLOW}; border-radius: 6px; }}

/* Rechte Spalte: Tutor */
.mtg-step {{ display: flex; align-items: center; gap: 10px; }}
.mtg-step b {{
  font-family: 'JetBrains Mono', monospace; font-size: 13px; padding: 5px 10px;
  border-radius: 6px; background: {NAVY}; color: {YELLOW};
}}
.mtg-step i {{ width: 14px; height: 14px; border-radius: 4px; border: 2px solid #8b95a3; box-sizing: border-box; display: inline-block; }}
.mtg-step i.on {{ background: {NAVY}; border-color: {NAVY}; }}
/* Tutor-Frage: Die LLM-Fragen sind oft mehrere Sätze lang, deshalb Fliesstext statt
   Überschrift (Inter, mittlere Grösse, ruhige Zeilenhöhe, begrenzte Zeilenlänge). */
.mtg-question {{
  font-family: Inter, system-ui, sans-serif; font-size: clamp(16px, 1.25vw, 18px); line-height: 1.6;
  font-weight: 500; color: {NAVY}; max-width: 68ch; margin: 10px 0 12px;
}}
/* Fragen der Beheben-Phase: kleiner als die Tutor-Frage, damit sie nicht wie eine Überschrift wirken. */
.mtg-question.small {{ font-size: clamp(15px, 1.15vw, 17px); line-height: 1.5; font-weight: 600; margin: 4px 0 8px; }}
.mtg-history {{ padding: 12px 14px; border-radius: 12px; background: #f3f4f6; margin-bottom: 10px; font-size: 14px; line-height: 1.45; }}
.mtg-history .mtg-label {{ font-size: 12px; }}
.mtg-answer {{ font-weight: 600; }}
.mtg-test {{
  padding: 14px 16px; border: 2px dashed #b45309; background: #fff6dc; border-radius: 14px;
  color: #7c2d12; font-size: 14px; line-height: 1.5; margin-bottom: 12px;
}}
.mtg-dark {{ padding: 24px; border-radius: 16px; background: {NAVY}; color: #ffffff; margin-bottom: 16px; }}
.mtg-dark h2 {{ color: #ffffff !important; margin: 6px 0 10px; font-size: clamp(24px, 2.4vw, 32px); }}
.mtg-dark p {{ color: #e5e9ef; margin: 0 0 8px; font-size: 16px; line-height: 1.5; }}
.mtg-box {{ padding: 20px; border-radius: 16px; border: 2px solid {NAVY}; margin-bottom: 16px; }}
.mtg-box p {{ margin: 8px 0 0; color: #374151; line-height: 1.55; }}
.mtg-pattern {{ border-radius: 16px; background: {NAVY}; overflow: hidden; margin-bottom: 20px; }}
.mtg-pattern .stripe {{ height: 10px; background: repeating-linear-gradient(135deg, {YELLOW} 0 14px, {NAVY} 14px 28px); }}
.mtg-pattern .body {{ padding: 20px; }}
.mtg-pattern p {{ font-family: 'Space Grotesk', sans-serif; font-size: 21px; line-height: 1.3; font-weight: 700; color: #ffffff; margin: 10px 0 0; }}

/* Willkommen: Einstufung */
.st-key-welcome_left {{
  background: {NAVY}; color: #ffffff; border-radius: 18px; padding: clamp(24px, 4vw, 56px);
  min-height: calc(100vh - 2 * var(--pad)); margin-top: var(--pad); box-sizing: border-box;
  display: flex; flex-direction: column;
}}
.st-key-welcome_left p, .st-key-welcome_left span, .st-key-welcome_left div {{ color: #ffffff; }}
.mtg-biglogo {{ display: flex; align-items: center; gap: 10px; }}
.mtg-biglogo b {{ font-family: 'Space Grotesk', sans-serif; font-size: 30px; letter-spacing: -0.02em; }}
.mtg-biglogo span {{
  font-family: 'JetBrains Mono', monospace; font-weight: 700; font-size: 26px;
  background: {YELLOW}; color: {NAVY} !important; padding: 4px 10px; border-radius: 8px;
}}
.mtg-minis {{ height: 8px; width: 260px; border-radius: 4px; margin: 14px 0 32px;
  background: repeating-linear-gradient(135deg, {YELLOW} 0 12px, {NAVY} 12px 24px); }}
.mtg-term {{ font-family: 'JetBrains Mono', monospace; font-size: 14px; line-height: 1.7; }}
.mtg-term span {{ color: #c9d1dc !important; }}
.mtg-term b {{ color: {YELLOW}; }}
.mtg-welcome-h1 {{
  font-family: 'Space Grotesk', sans-serif; font-size: clamp(30px, 3.6vw, 56px); line-height: 1.08; font-weight: 700;
  letter-spacing: -0.02em; margin: clamp(20px, 3vw, 36px) 0; max-width: 680px;
}}
.mtg-welcome-h1 em {{ font-style: normal; color: {YELLOW}; }}
.mtg-gapdia {{ display: flex; align-items: stretch; max-width: 680px; margin-bottom: 32px; }}
.mtg-gapdia .state {{ flex: 1; padding: 18px; border: 2px solid #ffffff; display: flex; flex-direction: column; gap: 4px; }}
.mtg-gapdia .state:first-child {{ border-radius: 12px 0 0 12px; }}
.mtg-gapdia .state:last-child {{ border-radius: 0 12px 12px 0; border-style: dashed; }}
.mtg-gapdia small {{ font-family: 'JetBrains Mono', monospace; font-size: 13px; color: #c9d1dc !important; }}
.mtg-gapdia strong {{ font-family: 'Space Grotesk', sans-serif; font-size: clamp(16px, 1.6vw, 22px); }}
.mtg-gapdia .gap {{
  flex: 0 0 clamp(72px, 8vw, 120px); display: flex; align-items: center; justify-content: center;
  background: repeating-linear-gradient(135deg, {YELLOW} 0 12px, {NAVY} 12px 24px);
}}
.mtg-gapdia .gap span {{
  font-family: 'JetBrains Mono', monospace; font-weight: 700; font-size: 14px;
  background: {NAVY}; color: {YELLOW} !important; padding: 4px 8px; border-radius: 6px;
}}
.st-key-welcome_right {{
  min-height: calc(100vh - 2 * var(--pad)); margin-top: var(--pad);
  justify-content: center; padding: 0 clamp(0px, 2vw, 32px); max-width: 620px;
}}
.st-key-welcome_right h2 {{ font-size: clamp(26px, 2.6vw, 38px); line-height: 1.15; margin: 10px 0 8px; }}
.st-key-welcome_right .stRadio, .st-key-welcome_right .stRadio > div {{ width: 100%; }}
.st-key-welcome_right [role="radiogroup"] {{ gap: 12px; width: 100%; }}
.st-key-welcome_right [role="radiogroup"] > div {{
  width: 100%; box-sizing: border-box; padding: 14px 18px;
  border: 2px solid #c3c9d2; border-radius: 14px; background: #ffffff;
}}
.st-key-welcome_right [role="radiogroup"] > div:has(input:checked) {{
  border-color: {NAVY}; background: #fff6cc; box-shadow: 4px 4px 0 {NAVY};
}}
.st-key-welcome_right [data-testid="stRadioOption"] {{ width: 100%; margin: 0; }}
.st-key-welcome_right [data-testid="stRadioOption"] p {{ font-size: 17px; font-weight: 700; }}
.st-key-welcome_right [data-testid="stRadioCaption"] {{ padding-left: 28px; }}
@media (max-width: 900px) {{
  .st-key-welcome_left, .st-key-welcome_right {{ min-height: 0; }}
  .st-key-welcome_right {{ padding: 8px 0 32px; }}
}}
.mtg-level-chip {{
  display: inline-block; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 700;
  padding: 3px 8px; border-radius: 6px; background: {YELLOW}; color: {NAVY} !important;
}}

/* Startseite */
.mtg-hero h1 {{ font-size: clamp(30px, 3.4vw, 48px) !important; line-height: 1.1; margin: 8px 0 12px; }}
.mtg-hero p {{ font-size: 17px; line-height: 1.55; color: #374151; max-width: 760px; }}
/* Übungskarten: bei schmalem Fenster umbrechen statt zusammenquetschen. */
[data-testid="stHorizontalBlock"]:has([class*="st-key-card_"]) {{ flex-wrap: wrap; row-gap: 16px; }}
[data-testid="stHorizontalBlock"]:has([class*="st-key-card_"]) > [data-testid="stColumn"] {{
  flex: 1 1 300px !important; min-width: min(300px, 100%) !important;
}}
[class*="st-key-card_"] {{
  border: 2px solid {NAVY}; border-radius: 18px; padding: 24px; background: #ffffff;
}}
.mtg-card-top {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }}
.mtg-status {{
  font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 700; letter-spacing: 0.04em;
  padding: 4px 9px; border-radius: 6px; white-space: nowrap;
}}
.mtg-status.open {{ border: 2px solid #c3c9d2; color: #4b5563; }}
.mtg-status.started {{ background: {YELLOW}; color: {NAVY}; border: 2px solid {NAVY}; }}
.mtg-status.done {{ background: {NAVY}; color: {YELLOW}; border: 2px solid {NAVY}; }}
[class*="st-key-card_"] h3 {{ font-size: 22px; margin: 6px 0 8px; }}
[class*="st-key-card_"] p {{ color: #374151; font-size: 15px; line-height: 1.5; }}

/* Buttons und Eingabefeld */
.stButton button, .stFormSubmitButton button {{
  min-height: 48px; border-radius: 12px; border: 2px solid {NAVY};
  background: #ffffff; color: {NAVY}; font-weight: 700;
}}
.stButton button[kind="primary"], .stFormSubmitButton button[kind="primaryFormSubmit"],
button[data-testid="stBaseButton-primary"], button[data-testid="stBaseButton-primaryFormSubmit"] {{
  background: {YELLOW}; color: {NAVY}; border: 2px solid {NAVY}; box-shadow: 4px 4px 0 {NAVY};
}}
.stButton button:hover, .stFormSubmitButton button:hover {{ border-color: {NAVY}; color: {NAVY}; filter: brightness(0.97); }}
.stTextArea textarea {{ border: 2px solid {NAVY} !important; border-radius: 12px; font-size: 16px; }}
[data-testid="stForm"] {{ border: none; padding: 0; }}

/* Menübalken links (Issue #43). Der Kopf von Streamlit ist ausgeblendet, damit
   fehlt auch der Knopf zum Wiederaufklappen. Darum lässt sich der Balken nicht
   zuklappen. */
section[data-testid="stSidebar"] {{ background: {NAVY}; min-width: 240px !important; max-width: 240px !important; }}
section[data-testid="stSidebar"] > div {{ background: {NAVY}; }}
[data-testid="stSidebarCollapseButton"], [data-testid="stSidebarHeader"] {{ display: none !important; }}
section[data-testid="stSidebar"] p, section[data-testid="stSidebar"] span,
section[data-testid="stSidebar"] div {{ color: #e5e9ef; }}
.mtg-side-logo {{ display: flex; align-items: center; gap: 6px; padding-top: 8px; }}
.mtg-side-logo b {{ font-family: 'Space Grotesk', sans-serif; font-size: 18px; color: #ffffff; }}
.mtg-side-logo span {{
  font-family: 'JetBrains Mono', monospace; font-weight: 700; font-size: 15px;
  background: {YELLOW}; color: {NAVY} !important; padding: 2px 7px; border-radius: 5px;
}}
.mtg-side-stripe {{ height: 6px; width: 100%; border-radius: 3px; margin: 12px 0 20px;
  background: repeating-linear-gradient(135deg, {YELLOW} 0 10px, {NAVY} 10px 20px); }}
section[data-testid="stSidebar"] [class*="st-key-nav_"] button {{
  justify-content: flex-start; min-height: 42px; padding: 6px 12px; border: none !important;
  background: transparent !important; box-shadow: none !important; color: #c9d1dc !important; font-weight: 600;
}}
section[data-testid="stSidebar"] [class*="st-key-nav_"] button p {{ color: inherit !important; text-align: left; }}
/* Streamlit zentriert Icon und Text in einem inneren Container, darum auch dort links. */
section[data-testid="stSidebar"] [class*="st-key-nav_"] button > div,
section[data-testid="stSidebar"] [class*="st-key-nav_"] button [data-testid="stMarkdownContainer"] {{
  justify-content: flex-start !important; text-align: left; width: 100%;
}}
section[data-testid="stSidebar"] [class*="st-key-nav_"] button:hover {{ background: {PANEL} !important; color: #ffffff !important; }}
section[data-testid="stSidebar"] [class*="st-key-nav_"] button[kind="primary"],
section[data-testid="stSidebar"] [class*="st-key-nav_"] button[data-testid="stBaseButton-primary"] {{
  background: #1c2d45 !important; color: {YELLOW} !important;
}}
section[data-testid="stSidebar"] [class*="st-key-nav_"] button:focus-visible {{ outline: 3px solid {YELLOW}; outline-offset: 1px; }}
.st-key-side_level {{ margin-top: 32px; padding: 14px; border-radius: 12px; background: {PANEL}; }}
.st-key-side_level button {{
  min-height: 36px !important; background: transparent !important; color: #ffffff !important;
  border: 1px solid #3b4d66 !important; box-shadow: none !important; font-size: 14px;
}}
.st-key-side_level button p {{ color: #ffffff !important; }}

/* Seitenkopf der Menü-Seiten */
.mtg-path {{ font-family: 'JetBrains Mono', monospace; font-size: 13px; color: #6b7280; margin-top: 28px; }}
.mtg-page h1 {{ font-size: clamp(30px, 3.2vw, 44px) !important; line-height: 1.1; margin: 8px 0 6px; padding: 0 !important; }}
.mtg-page p {{ font-size: 16px; line-height: 1.5; color: #4b5563; max-width: 760px; margin: 0 0 20px; }}

/* Home: Tagesaufgabe im Fokus, rechts der Wochenkalender */
.st-key-today {{ background: {NAVY}; border-radius: 18px; padding: clamp(20px, 2.6vw, 32px); }}
.st-key-today p, .st-key-today span, .st-key-today div {{ color: #e5e9ef; }}
/* Der helle Text oben gilt sonst auch im gelben Knopf, das gibt zu wenig Kontrast. */
.st-key-today .stButton button, .st-key-today .stButton button p {{ color: {NAVY} !important; }}
.st-key-today h2 {{ color: #ffffff !important; font-size: clamp(24px, 2.4vw, 32px); line-height: 1.2; margin: 14px 0 10px; }}
.mtg-chips {{ display: flex; flex-wrap: wrap; gap: 8px; }}
.mtg-chip {{
  font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 700; letter-spacing: 0.04em;
  padding: 3px 8px; border-radius: 6px; border: 1px solid #c9d1dc; color: #ffffff !important;
}}
.mtg-chip.yellow {{ background: {YELLOW}; border-color: {YELLOW}; color: {NAVY} !important; }}
/* Wochenkalender auf Home: ein Tag pro Zeile, damit er in die schmale Spalte passt */
.mtg-cal {{ padding: 16px 18px; border-radius: 16px; border: 2px solid {NAVY}; margin-bottom: 14px; }}
.mtg-cal .row {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }}
.mtg-cal strong {{ font-family: 'Space Grotesk', sans-serif; font-size: 17px; }}
.mtg-cal .count {{ font-family: 'JetBrains Mono', monospace; font-size: 13px; color: #4b5563; }}
.mtg-cal ol {{ list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 6px; }}
.mtg-cal li {{
  display: grid; grid-template-columns: 70px 1fr auto; align-items: center; gap: 10px;
  padding: 7px 10px; border-radius: 10px; border: 1px dashed #b3bbc6; font-size: 14px; line-height: 1.3;
}}
.mtg-cal li .day {{ font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 700; color: #4b5563; }}
.mtg-cal li .what {{ display: flex; flex-direction: column; gap: 2px; min-width: 0; color: {NAVY}; }}
.mtg-cal li .what span {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.mtg-cal li .none {{ color: #9ca3af; }}
.mtg-cal li.past {{ border: 1px solid #e5e7eb; }}
.mtg-cal li.past .day {{ color: #9ca3af; }}
.mtg-cal li.done {{ border: 1px solid {NAVY}; background: #f3f4f6; }}
.mtg-cal li.today {{ border: 2px solid {NAVY}; background: #fff6cc; box-shadow: 3px 3px 0 {NAVY}; font-weight: 600; }}
.mtg-cal li.today .day {{ color: {NAVY}; }}
.mtg-cal .tag {{
  font-family: 'JetBrains Mono', monospace; font-size: 11px; padding: 2px 6px; border-radius: 5px;
  background: {NAVY}; color: {YELLOW};
}}
.mtg-cal small {{ display: block; margin-top: 10px; color: #4b5563; font-size: 13px; }}

/* Learning Journey */
.mtg-sample {{
  display: inline-block; font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 700;
  letter-spacing: 0.05em; padding: 2px 7px; border-radius: 5px; border: 1px dashed #b45309; color: #b45309;
}}
.mtg-stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-bottom: 24px; }}
.mtg-stats > div {{ padding: 16px 18px; border-radius: 14px; border: 2px solid {NAVY}; }}
.mtg-stats .head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
.mtg-stats strong {{ font-family: 'Space Grotesk', sans-serif; font-size: 16px; }}
.mtg-days {{ display: flex; gap: 6px; margin-top: 12px; }}
.mtg-days i {{ width: 22px; height: 22px; border-radius: 5px; background: #e5e7eb; display: inline-block; }}
.mtg-days i.on {{ background: {YELLOW}; border: 2px solid {NAVY}; box-sizing: border-box; }}
.mtg-bars {{ margin-top: 10px; font-family: 'JetBrains Mono', monospace; font-size: 12px; }}
.mtg-bars div {{ display: grid; grid-template-columns: 60px 1fr 24px; align-items: center; gap: 8px; margin-top: 6px; }}
.mtg-bars span.bar {{ height: 10px; border-radius: 5px; background: #e5e7eb; overflow: hidden; display: block; }}
.mtg-bars span.bar span {{ display: block; height: 100%; background: {YELLOW}; border-right: 2px solid {NAVY}; }}
.st-key-journey_topic [role="radiogroup"] {{ flex-wrap: wrap; gap: 8px; }}
.st-key-journey_topic [role="radiogroup"] > label {{
  padding: 5px 14px; border: 2px solid {NAVY}; border-radius: 999px; margin: 0;
}}
.st-key-journey_topic [role="radiogroup"] > label > div:first-child {{ display: none; }}
.st-key-journey_topic [role="radiogroup"] > label:has(input:checked) {{ background: {NAVY}; }}
.st-key-journey_topic [role="radiogroup"] > label:has(input:checked) p {{ color: {YELLOW} !important; }}
[data-testid="stHorizontalBlock"]:has([class*="st-key-jcard_"]) {{ flex-wrap: wrap; row-gap: 16px; }}
[data-testid="stHorizontalBlock"]:has([class*="st-key-jcard_"]) > [data-testid="stColumn"] {{
  flex: 1 1 260px !important; min-width: min(260px, 100%) !important;
}}
[class*="st-key-jcard_"] {{
  border: 2px dashed #b3bbc6; border-radius: 16px; padding: 18px 20px; background: #ffffff; min-height: 190px;
}}
[class*="st-key-jcard_"]:has(.mtg-jcard-on) {{
  border: 2px solid {NAVY}; box-shadow: 4px 4px 0 {YELLOW}; padding-top: 0; overflow: hidden;
}}
.mtg-jcard-on .stripe {{ height: 8px; margin: 0 -20px 14px; background: repeating-linear-gradient(135deg, {YELLOW} 0 12px, {NAVY} 12px 24px); }}
.mtg-jcard-top {{ display: flex; justify-content: space-between; gap: 8px; }}
.mtg-jcard-top .saved {{ font-size: 12px; font-weight: 700; color: #15803d; }}
.mtg-jcard-q {{ font-family: 'Space Grotesk', sans-serif; font-size: 17px; line-height: 1.35; font-weight: 700; color: {NAVY}; margin: 10px 0 8px; }}
.mtg-jcard-locked {{ font-family: 'Space Grotesk', sans-serif; font-size: 17px; line-height: 1.35; font-weight: 700; color: #4b5563; margin: 10px 0 8px; }}
[class*="st-key-jcard_"] small {{ color: #4b5563; font-size: 13px; line-height: 1.4; display: block; }}
</style>
"""

st.set_page_config(
    page_title="Mind the Gap · Security-Tutor", page_icon="🛡️", layout="wide", initial_sidebar_state="expanded"
)


@st.cache_resource
def get_exercises() -> dict[str, Exercise]:
    return load_all(REPO_ROOT / "exercises")


def esc(text: str) -> str:
    """Escaped Text für HTML. Ja, auch in der eigenen App: genau darum geht es."""
    return html.escape(text.strip())


# --- Sitzungszustand -------------------------------------------------------


EXERCISE_KEYS = (
    "exercise_id", "state", "history", "pending", "question", "grade_error",
    "fix_step", "fix_order", "fix_own", "fix_pick", "fix_reason", "fix_error",
)  # fmt: skip

# Beheben-Phase nach dem Abschluss der Stufen (README, Entscheid "Fix-Auswahl"):
# zuerst ein eigener Vorschlag, die Auswahl nur auf Wunsch, mit Begründung.
FIX_ASK, FIX_CHOOSE, FIX_DONE = "ask", "choose", "done"
FIX_VERDICT_LABELS = {"correct": "Passt", "partial": "Teilweise", "wrong": "Passt nicht"}


def begin(exercise_id: str) -> None:
    exercise = get_exercises()[exercise_id]
    st.session_state.exercise_id = exercise_id
    st.session_state.state = start(with_hook=HOOK_ENABLED and exercise.hook is not None)
    st.session_state.history = []  # pro Antwort: Stufe, Frage, Antwort, Urteil
    st.session_state.pending = None  # Antwort, die noch bewertet werden muss
    st.session_state.question = None  # nur MODE=llm: GuardedQuestion der aktuellen Stufe
    st.session_state.grade_error = None  # nur MODE=llm: Meldung, wenn der Grader nicht antwortet
    st.session_state.fix_step = FIX_ASK
    # Reihenfolge der Fix-Optionen einmal pro Start mischen: In der Datei steht
    # die richtige Option oft zuerst, und Reruns sollen sie nicht neu mischen.
    st.session_state.fix_order = random.sample(range(len(exercise.close.fix_choices)), len(exercise.close.fix_choices))
    st.session_state.fix_own = None  # eigener Vorschlag der Person
    st.session_state.fix_pick = None  # Index in close.fix_choices
    st.session_state.fix_reason = None  # Begründung der Wahl
    st.session_state.fix_error = None


# Status pro Übung (Issue: angefangen, erledigt, offen). Beim Verlassen einer Übung
# wird ihr Stand gemerkt, ein Klick auf die Karte macht dort weiter. Der Stand lebt
# nur in der Browser-Sitzung, wie die Einstufung (development.md: keine Persistenz
# über die JSONL-Logs hinaus).
STATUS_OPEN, STATUS_STARTED, STATUS_DONE = "open", "started", "done"


def saved_runs() -> dict[str, dict]:
    if "saved_runs" not in st.session_state:
        st.session_state.saved_runs = {}
    return st.session_state.saved_runs


def save_current_run() -> None:
    """Merkt den Stand der offenen Übung, damit man später weitermachen kann."""
    exercise_id = st.session_state.get("exercise_id")
    if exercise_id is None:
        return
    saved_runs()[exercise_id] = {key: copy.deepcopy(st.session_state.get(key)) for key in EXERCISE_KEYS}
    # Tag des Abschlusses für den Wochenkalender auf Home. Wird eine Übung neu
    # gestartet, zählt sie nicht mehr als erledigt.
    if run_status(exercise_id) == STATUS_DONE:
        done_dates().setdefault(exercise_id, today_local())
    else:
        done_dates().pop(exercise_id, None)


def today_local() -> dt.date:
    """Heutiges Datum in Europe/Zurich, wie in den Logs."""
    return turn_log.now().date()


def done_dates() -> dict[str, dt.date]:
    """Abschlussdatum pro erledigter Übung, nur in der Browser-Sitzung."""
    if "done_dates" not in st.session_state:
        st.session_state.done_dates = {}
    return st.session_state.done_dates


def run_status(exercise_id: str) -> str:
    run = saved_runs().get(exercise_id)
    if run is None:
        return STATUS_OPEN
    if run["state"].done and run["fix_step"] == FIX_DONE:
        return STATUS_DONE
    return STATUS_STARTED


def run_position(exercise_id: str) -> str:
    """Wo eine angefangene Übung steht, für die Karte."""
    state = saved_runs()[exercise_id]["state"]
    if state.done:
        return "Beheben"
    if state.in_hook:
        return "Einstieg"
    return f"Stufe {state.stage} von {LAST_STAGE}"


def resume(exercise_id: str) -> None:
    """Macht bei einer angefangenen oder erledigten Übung weiter, sonst Neustart."""
    run = saved_runs().get(exercise_id)
    if run is None:
        begin(exercise_id)
        return
    for key, value in run.items():
        st.session_state[key] = copy.deepcopy(value)


def back_to_selection() -> None:
    """Verlässt die Übung. Zurück geht es auf die Menü-Seite, von der man kam."""
    save_current_run()
    for key in EXERCISE_KEYS:
        st.session_state.pop(key, None)


# Menübalken (Issue #43). Die gewählte Seite steht in der Sitzung, Start ist Home.
PAGE_HOME, PAGE_TASKS, PAGE_JOURNEY = "home", "tasks", "journey"
PAGES = (
    (PAGE_HOME, "Home", ":material/home:"),
    (PAGE_TASKS, "Aufgaben", ":material/terminal:"),
    (PAGE_JOURNEY, "Learning Journey", ":material/route:"),
)


def current_page() -> str:
    return st.session_state.get("page", PAGE_HOME)


def go_to(page: str) -> None:
    """Menü-Klick. In einer Übung wird ihr Stand gemerkt, wie beim Verlassen."""
    if "exercise_id" in st.session_state:
        back_to_selection()
    st.session_state.page = page


def submit_answer() -> None:
    answer = st.session_state.get("answer_input", "").strip()
    if answer:
        st.session_state.pending = answer
        st.session_state.answer_input = ""
        if MODE == "llm":
            # Einmal pro Antwort loggen, auch wenn die Bewertung wiederholt werden muss.
            exercise = get_exercises()[st.session_state.exercise_id]
            session.log_answer(session_context(), exercise, st.session_state.state.stage, answer)


def judge(verdict: Verdict) -> None:
    """MODE=fixed: Die Testleitung bewertet per Knopf."""
    exercise = get_exercises()[st.session_state.exercise_id]
    record(exercise, verdict, exercise.stages[st.session_state.state.stage].hint)


def leave_hook() -> None:
    st.session_state.state = finish_hook(st.session_state.state)


def submit_fix() -> None:
    """Eigener Fix-Vorschlag. Leer zählt nicht."""
    own = st.session_state.get("fix_input", "").strip()
    if not own:
        st.session_state.fix_error = "Schreib zuerst deinen Vorschlag, oder lass dir Optionen zeigen."
        return
    st.session_state.fix_own = own
    st.session_state.fix_error = None
    st.session_state.fix_step = FIX_DONE


def ask_for_fix_choices() -> None:
    """Die Person findet keinen eigenen Fix. Ohne Optionen in der Übung direkt zur Lösung."""
    exercise = get_exercises()[st.session_state.exercise_id]
    st.session_state.fix_error = None
    st.session_state.fix_step = FIX_CHOOSE if exercise.close.fix_choices else FIX_DONE


def submit_fix_choice() -> None:
    """Wahl aus den Optionen, nur mit Begründung."""
    pick = st.session_state.get("fix_choice")
    reason = st.session_state.get("fix_reason_input", "").strip()
    if pick is None or not reason:
        st.session_state.fix_error = "Wähl eine Option und begründe deine Wahl in einem Satz."
        return
    st.session_state.fix_pick = pick
    st.session_state.fix_reason = reason
    st.session_state.fix_error = None
    st.session_state.fix_step = FIX_DONE


# --- LLM-Modus -------------------------------------------------------------


def session_context() -> session.SessionContext:
    """Pseudonyme Sitzung: zufällige ID pro Browser-Sitzung, keine Namen."""
    if "session_id" not in st.session_state:
        st.session_state.session_id = turn_log.new_session_id()
    return session.SessionContext(
        session=st.session_state.session_id,
        hook=HOOK,
        prior_knowledge=st.session_state.level,
        log_dir=turn_log.LOG_DIR,
    )


def current_question(exercise: Exercise) -> str:
    """Frage der aktuellen Stufe. Im LLM-Modus einmal pro Stufe erzeugt und gemerkt."""
    state = st.session_state.state
    if MODE == "fixed":
        return exercise.stages[state.stage].hint

    cached = st.session_state.question
    if cached is None or cached.stage != state.stage:
        history = st.session_state.history
        previous = history[-1]["answer"] if history else None
        with st.spinner("Der Tutor formuliert die nächste Frage … Das kann bis zu zwei Minuten dauern."):
            cached = session.ask_question(session_context(), exercise, state.stage, get_exercises(), previous)
        st.session_state.question = cached
    return cached.text


def record(exercise: Exercise, verdict: Verdict, question: str) -> None:
    """Antwort mit Urteil in den Verlauf übernehmen und zur nächsten Stufe."""
    state = st.session_state.state
    st.session_state.history.append(
        {
            "stage": state.stage,
            "question": question,
            "answer": st.session_state.pending,
            "verdict": verdict,
            "level": st.session_state.level,
        }
    )
    st.session_state.state = on_verdict(state, verdict)
    st.session_state.pending = None


def grade_pending(exercise: Exercise, question: str) -> None:
    """Bewertet die offene Antwort mit LLM 2. Bei einem Fehler bleibt sie stehen."""
    with st.spinner("Deine Antwort wird ausgewertet … Das kann einen Moment dauern."):
        try:
            grading = session.grade_answer(
                session_context(), exercise, st.session_state.state, st.session_state.pending
            )
        except LLMError as exc:
            st.session_state.grade_error = str(exc)
            return
    record(exercise, grading.result.verdict, question)  # gleicher Übergang wie grading.state
    st.session_state.grade_error = None
    st.rerun()


def retry_grading() -> None:
    st.session_state.grade_error = None


# --- Bausteine -------------------------------------------------------------


def show_header(label: str, progress: int | None = None) -> None:
    """Navy-Header mit Logo, Label und optional 4 Fortschrittsbalken."""
    bars = ""
    if progress is not None:
        cells = "".join(f'<div class="{"on" if n <= progress else ""}"></div>' for n in range(1, LAST_STAGE + 2))
        bars = f'<div class="mtg-progress" aria-label="Fortschritt: Teil {progress} von {LAST_STAGE + 1}">{cells}</div>'
    st.markdown(
        f"""
        <div class="mtg-header">
          <div class="mtg-logo" role="img" aria-label="Mind the Gap"><b>mind the</b><span>gap_</span></div>
          <div class="mtg-lesson"><span>{esc(label)}</span>{bars}</div>
        </div>
        <div class="mtg-stripe" aria-hidden="true"></div>
        """,
        unsafe_allow_html=True,
    )


def show_code(code: str, filename: str) -> None:
    rows = "".join(
        f'<div><span class="n">{i}</span><span class="t">{html.escape(line)}</span></div>'
        for i, line in enumerate(code.rstrip("\n").split("\n"), start=1)
    )
    st.markdown(
        f"""
        <div class="mtg-code">
          <div class="mtg-code-bar"><i></i><i></i><i></i>
            <span style="margin-left:8px;color:#c9d1dc;min-width:0;overflow-wrap:anywhere">{esc(filename)}</span>
            <span class="right">von der KI erzeugt</span></div>
          <div class="mtg-code-body">{rows}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# --- Ansichten -------------------------------------------------------------


def save_level() -> None:
    choice = st.session_state.get("level_choice")
    if choice is not None:
        st.session_state.level = PriorKnowledge(choice)


def change_level() -> None:
    st.session_state.pop("level", None)
    back_to_selection()


def show_welcome() -> None:
    """Pflichtschritt vor der ersten Übung: Selbsteinschätzung des Vorwissens."""
    left, right = st.columns(2, gap="large")
    with left:
        with st.container(key="welcome_left"):
            st.markdown(
                """
                <div class="mtg-biglogo" role="img" aria-label="Mind the Gap"><b>mind the</b><span>gap_</span></div>
                <div class="mtg-minis" aria-hidden="true"></div>
                <div class="mtg-term"><span><b>$</b> ai --generate frontend</span><br>
                <span>build passed · tests passed · ready to ship?</span></div>
                <div class="mtg-welcome-h1">Erkenne die Lücke zwischen Code, der <em>läuft</em>, und Code, der <em>sicher</em> ist.</div>
                <div class="mtg-gapdia" role="img" aria-label="Zwischen 'es läuft' und 'es ist sicher' liegt die Lücke">
                  <div class="state"><small>ZUSTAND A</small><strong>Es läuft</strong></div>
                  <div class="gap"><span>die Lücke</span></div>
                  <div class="state"><small>ZUSTAND B</small><strong>Es ist sicher</strong></div>
                </div>
                <p style="color:#c9d1dc;font-size:16px;line-height:1.5;max-width:520px">
                Kurze Übungen zu Entscheidungen, die die KI für dich trifft. Fragen statt Antworten.</p>
                """,
                unsafe_allow_html=True,
            )
    with right:
        with st.container(key="welcome_right"):
            st.markdown(
                '<span class="mtg-label">Einstufung · vor deiner ersten Übung</span>'
                "<h2>Wie viel weisst du über Web-Security?</h2>"
                '<p style="color:#4b5563;font-size:16px;line-height:1.5">Der Tutor passt die Formulierung seiner Fragen an dich an. '
                "Du kannst das später jederzeit ändern.</p>",
                unsafe_allow_html=True,
            )
            options = list(PriorKnowledge)
            current = st.session_state.get("level")
            st.radio(
                "Vorwissen",
                options=[level.value for level in options],
                index=options.index(current) if current in options else None,
                format_func=lambda value: f"{LEVELS[PriorKnowledge(value)].number}  {LEVELS[PriorKnowledge(value)].title}",
                captions=[LEVELS[level].description for level in options],
                key="level_choice",
                label_visibility="collapsed",
            )
            chosen = st.session_state.get("level_choice") is not None
            st.button("Weiter →", type="primary", on_click=save_level, disabled=not chosen)
            if not chosen:
                st.caption("Wähl zuerst eine Stufe aus. Erst danach kannst du eine Übung starten.")


def status_chip(exercise_id: str, status: str) -> str:
    if status == STATUS_DONE:
        return '<span class="mtg-status done">✓ Erledigt</span>'
    if status == STATUS_STARTED:
        return f'<span class="mtg-status started">Angefangen · {esc(run_position(exercise_id))}</span>'
    return '<span class="mtg-status open">Offen</span>'


def show_sidebar() -> None:
    """Menübalken links: Logo, drei Seiten, unten das Vorwissen."""
    page = current_page() if "exercise_id" not in st.session_state else None
    with st.sidebar:
        st.markdown(
            '<div class="mtg-side-logo" role="img" aria-label="Mind the Gap"><b>mind the</b><span>gap_</span></div>'
            '<div class="mtg-side-stripe" aria-hidden="true"></div>',
            unsafe_allow_html=True,
        )
        for key, label, icon in PAGES:
            st.button(
                label,
                key=f"nav_{key}",
                icon=icon,
                type="primary" if key == page else "secondary",
                on_click=go_to,
                args=(key,),
                use_container_width=True,
            )
        with st.container(key="side_level"):
            level = st.session_state.level
            st.markdown(
                f'<span class="mtg-label" style="color:#c9d1dc">Vorwissen</span><br>'
                f'<span class="mtg-level-chip">{esc(LEVELS[level].number)}</span> '
                f'<span style="font-weight:600">{esc(LEVELS[level].title)}</span>',
                unsafe_allow_html=True,
            )
            st.button("Einstufung ändern", on_click=change_level, key="change_level", use_container_width=True)


def show_page_head(path: str, title: str, subtitle: str) -> None:
    """Kopf der Menü-Seiten: Pfad wie im Terminal, Titel, ein Satz."""
    st.markdown(
        f'<div class="mtg-page"><div class="mtg-path">~/{esc(path)}</div>'
        f"<h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>",
        unsafe_allow_html=True,
    )


def shorten(text: str, limit: int = 220) -> str:
    """Kürzt Fliesstext an einer Wortgrenze, damit die Tagesaufgabe nicht überlädt."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + " …"


def todays_exercise(exercises: dict[str, Exercise]) -> str | None:
    """Tagesaufgabe: die erste Übung (nach `order`), die noch nicht erledigt ist."""
    return next((exercise_id for exercise_id in exercises if run_status(exercise_id) != STATUS_DONE), None)


START_LABELS = {STATUS_OPEN: "Übung starten →", STATUS_STARTED: "Weitermachen →", STATUS_DONE: "Ergebnis ansehen"}


WEEKDAYS = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


def week_plan(exercises: dict[str, Exercise], today: dt.date) -> tuple[list[tuple[dt.date, list[str]]], int]:
    """Plan der laufenden Woche (Mo bis So), eine Übung pro Tag.

    Erledigte Übungen stehen am Tag ihres Abschlusses. Ist heute noch nichts
    erledigt, ist heute die Tagesaufgabe dran, sonst geht es morgen weiter. Die
    übrigen offenen Übungen folgen in `order` auf die nächsten Tage. Zurück
    kommt die Liste der Tage und wie viele Übungen nicht mehr in die Woche passen.
    """
    dates = done_dates()
    queue = [exercise_id for exercise_id in exercises if run_status(exercise_id) != STATUS_DONE]
    done_today = any(day == today for day in dates.values())
    monday = today - dt.timedelta(days=today.weekday())
    days = []
    for offset in range(7):
        day = monday + dt.timedelta(days=offset)
        ids = [exercise_id for exercise_id in exercises if dates.get(exercise_id) == day]
        if queue and (day > today or (day == today and not done_today)):
            ids.append(queue.pop(0))
        days.append((day, ids))
    return days, len(queue)


def show_week(exercises: dict[str, Exercise], today: dt.date) -> None:
    """Wochenkalender auf Home: was erledigt ist, was heute und danach dran ist."""
    days, overflow = week_plan(exercises, today)
    numbers = {exercise_id: number for number, exercise_id in enumerate(exercises, start=1)}
    rows = []
    for day, ids in days:
        label = f"{WEEKDAYS[day.weekday()]} {day:%d.%m.}"
        if not ids:
            css = "past" if day < today else ("today" if day == today else "")
            entry = '<span class="none">–</span>'
        else:
            entries = []
            for exercise_id in ids:
                done = run_status(exercise_id) == STATUS_DONE
                mark = "✓ " if done else ""
                entries.append(f"<span>{mark}{numbers[exercise_id]:02d} · {esc(exercises[exercise_id].title)}</span>")
            entry = "".join(entries)
            if day == today:
                css = "today"
            elif all(run_status(exercise_id) == STATUS_DONE for exercise_id in ids):
                css = "done"
            else:
                css = "planned" if day > today else "past"
        tag = '<b class="tag">HEUTE</b>' if day == today else ""
        rows.append(f'<li class="{css}"><span class="day">{label}</span><span class="what">{entry}</span>{tag}</li>')
    note = f"<small>Danach: {overflow} weitere Übung{'en' if overflow != 1 else ''}.</small>" if overflow else ""
    st.markdown(
        f"""
        <div class="mtg-cal">
          <div class="row"><strong>Deine Woche</strong><span class="count">KW {today.isocalendar()[1]}</span></div>
          <ol aria-label="Wochenplan, eine Übung pro Tag">{"".join(rows)}</ol>
          {note}
        </div>
        """,
        unsafe_allow_html=True,
    )


def show_home(exercises: dict[str, Exercise]) -> None:
    """Dashboard: Fokus auf die Tagesaufgabe, daneben der Wochenkalender."""
    today = todays_exercise(exercises)
    statuses = {exercise_id: run_status(exercise_id) for exercise_id in exercises}
    date = today_local()
    # Pro Tag eine Übung: Ist heute schon eine erledigt, zeigt Home das an und
    # bietet die nächste nur noch zum Vorziehen an.
    done_today = any(day == date for day in done_dates().values())
    finished_for_today = done_today and today is not None and statuses[today] == STATUS_OPEN

    if today is None:
        subtitle = "Alle Übungen sind erledigt. Deine Prüfmuster findest du in der Learning Journey."
    elif finished_for_today:
        subtitle = f"Deine Übung für heute ist erledigt. Morgen: {exercises[today].title}."
    else:
        subtitle = f"Eine KI-Entscheidung pro Tag. Heute: {exercises[today].title}."
    show_page_head("home", "Grüezi!", subtitle)

    left, right = st.columns([3, 2], gap="medium")
    with left:
        with st.container(key="today"):
            if today is None:
                st.markdown(
                    '<div class="mtg-chips"><span class="mtg-chip yellow">ALLES ERLEDIGT</span></div>'
                    "<h2>Du hast alle Übungen abgeschlossen.</h2>"
                    "<p>Wiederhole eine Übung unter Aufgaben oder schau dir deine Prüfmuster an.</p>",
                    unsafe_allow_html=True,
                )
                st.button("Zur Learning Journey →", type="primary", key="today_journey", on_click=go_to, args=(PAGE_JOURNEY,))
            elif finished_for_today:
                number = list(exercises).index(today) + 1
                st.markdown(
                    '<div class="mtg-chips"><span class="mtg-chip yellow">✓ TAGESAUFGABE ERLEDIGT</span></div>'
                    "<h2>Gut gemacht, für heute bist du fertig.</h2>"
                    f'<p style="font-size:16px;line-height:1.55;margin-bottom:18px">Morgen ist Übung {number:02d} dran: '
                    f"{esc(exercises[today].title)}. Du kannst sie auch jetzt schon machen.</p>",
                    unsafe_allow_html=True,
                )
                st.button("Nächste Übung vorziehen →", type="primary", key=f"today_{today}", on_click=resume, args=(today,))
            else:
                exercise = exercises[today]
                number = list(exercises).index(today) + 1
                status = statuses[today]
                chips = '<span class="mtg-chip yellow">HEUTE</span>' f'<span class="mtg-chip">ÜBUNG {number:02d}</span>'
                if status == STATUS_STARTED:
                    chips += f'<span class="mtg-chip">ANGEFANGEN · {esc(run_position(today)).upper()}</span>'
                st.markdown(
                    f'<div class="mtg-chips">{chips}</div>'
                    f"<h2>{esc(exercise.title)}</h2>"
                    f'<p style="font-size:16px;line-height:1.55;margin-bottom:18px">{esc(shorten(exercise.scenario.requirement))}</p>',
                    unsafe_allow_html=True,
                )
                st.button(START_LABELS[status], type="primary", key=f"today_{today}", on_click=resume, args=(today,))
                st.markdown(
                    '<p style="color:#c9d1dc;font-size:14px;margin-top:10px">Fragen statt Antworten. '
                    "Die Lösung kommt spätestens nach Stufe 3.</p>",
                    unsafe_allow_html=True,
                )
    with right:
        show_week(exercises, date)
        st.button("Zur Learning Journey →", key="home_journey", on_click=go_to, args=(PAGE_JOURNEY,), use_container_width=True)


# Themen für den Filter der Learning Journey. Die Übungsdateien haben (noch) kein
# Themenfeld, darum steht die Zuordnung hier. Neue Übungen landen unter "Weitere".
TOPICS = {
    "api-key-frontend": "Secrets",
    "strapi-auth-false": "Zugriffsrechte",
    "xss-projektsuche": "XSS",
    "kommentare-bereinigt": "XSS",
}
TOPIC_ALL, TOPIC_OTHER = "Alle", "Weitere"

# Beispieldaten für Serie und Verlauf (Issue #43: bewusste Limitation). Die App
# speichert nichts über die Browser-Sitzung hinaus, also gibt es keine echte Serie.
# Die Werte sind erfunden, aber plausibel für vier Übungen.
SAMPLE_STREAK_DAYS = 5  # von 7 Tagen dieser Woche
SAMPLE_FOUND_PER_STAGE = {1: 2, 2: 1, 3: 1}  # Lücken selbst gefunden, nach Stufe


def topic_of(exercise_id: str) -> str:
    return TOPICS.get(exercise_id, TOPIC_OTHER)


def show_journey(exercises: dict[str, Exercise]) -> None:
    """Learning Journey: Prüfmuster pro Übung, dazu Serie und Verlauf als Beispieldaten."""
    show_page_head(
        "learning-journey",
        "Deine Learning Journey",
        "Fragen, die du bei jedem KI-Code stellen kannst, in deinen Projekten und später im Job. "
        "Pro Übung ein Prüfmuster.",
    )
    days = "".join(f'<i class="{"on" if n < SAMPLE_STREAK_DAYS else ""}"></i>' for n in range(7))
    most = max(SAMPLE_FOUND_PER_STAGE.values())
    bars = "".join(
        f'<div><span>Stufe {stage}</span><span class="bar"><span style="width:{100 * count // most}%"></span></span>'
        f"<span>{count}</span></div>"
        for stage, count in SAMPLE_FOUND_PER_STAGE.items()
    )
    st.markdown(
        f"""
        <div class="mtg-stats">
          <div><div class="head"><strong>{SAMPLE_STREAK_DAYS}-Tage-Serie</strong><span class="mtg-sample">BEISPIEL</span></div>
            <div class="mtg-days" aria-label="{SAMPLE_STREAK_DAYS} von 7 Tagen diese Woche">{days}</div></div>
          <div><div class="head"><strong>Lücken selbst gefunden</strong><span class="mtg-sample">BEISPIEL</span></div>
            <div class="mtg-bars">{bars}</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.caption(
        "Serie und «Lücken selbst gefunden» sind Beispieldaten. Der Prototyp speichert deinen Verlauf "
        "nicht über die Sitzung hinaus."
    )

    topics = [TOPIC_ALL] + sorted({topic_of(exercise_id) for exercise_id in exercises})
    chosen = st.radio(
        "Thema", topics, horizontal=True, key="journey_topic", label_visibility="collapsed"
    ) or TOPIC_ALL
    shown = [
        (number, exercise_id, exercise)
        for number, (exercise_id, exercise) in enumerate(exercises.items(), start=1)
        if chosen == TOPIC_ALL or topic_of(exercise_id) == chosen
    ]
    columns = st.columns(3, gap="medium")
    for index, (number, exercise_id, exercise) in enumerate(shown):
        with columns[index % len(columns)]:
            with st.container(key=f"jcard_{exercise_id}"):
                label = f"#{number:02d} · {topic_of(exercise_id).upper()}"
                if run_status(exercise_id) == STATUS_DONE:
                    st.markdown(
                        '<div class="mtg-jcard-on"><div class="stripe" aria-hidden="true"></div>'
                        f'<div class="mtg-jcard-top"><span class="mtg-label">{esc(label)}</span>'
                        '<span class="saved">Gespeichert</span></div>'
                        f'<div class="mtg-jcard-q">{esc(exercise.close.pruefmuster)}</div>'
                        f"<small>Aus: {esc(exercise.title)}</small></div>",
                        unsafe_allow_html=True,
                    )
                    st.button("Nochmals üben →", key=f"journey_{exercise_id}", on_click=begin, args=(exercise_id,))
                else:
                    # Das Prüfmuster verrät die Lücke, darum erst nach der Übung.
                    st.markdown(
                        f'<span class="mtg-label">{esc(label)}</span>'
                        f'<div class="mtg-jcard-locked">Wird mit Übung {number:02d} freigeschaltet</div>'
                        f"<small>{esc(exercise.title)}</small>",
                        unsafe_allow_html=True,
                    )


def show_selection(exercises: dict[str, Exercise]) -> None:
    st.markdown('<div class="mtg-path">~/aufgaben</div>', unsafe_allow_html=True)
    st.markdown(
        f"""
        <div class="mtg-hero">
          <span class="mtg-label">{esc(MODE_LABELS[MODE])}</span>
          <h1>Hält die Entscheidung der KI?</h1>
          <p>Jede Übung zeigt einen Kursauftrag, den Chat mit der KI und den Code, den die KI
          geliefert hat. Der Tutor sagt dir nicht, ob und wo eine Lücke steckt. Er stellt dir
          bis zu drei Fragen, die dich beim Prüfen leiten.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    columns = st.columns(min(len(exercises), 3), gap="medium")
    for index, (exercise_id, exercise) in enumerate(exercises.items()):
        with columns[index % len(columns)]:
            with st.container(key=f"card_{exercise_id}"):
                status = run_status(exercise_id)
                st.markdown(
                    f'<div class="mtg-card-top"><span class="mtg-label">Übung {index + 1:02d}</span>'
                    f"{status_chip(exercise_id, status)}</div>"
                    f"<h3>{esc(exercise.title)}</h3>"
                    f"<p>{esc(exercise.scenario.requirement)}</p>",
                    unsafe_allow_html=True,
                )
                label = {
                    STATUS_OPEN: "Übung starten →",
                    STATUS_STARTED: "Weitermachen →",
                    STATUS_DONE: "Ergebnis ansehen",
                }[status]
                st.button(
                    label,
                    key=f"start_{exercise_id}",
                    type="secondary" if status == STATUS_DONE else "primary",
                    on_click=resume,
                    args=(exercise_id,),
                )
                if status == STATUS_DONE:
                    st.button("Neu starten", key=f"restart_{exercise_id}", on_click=begin, args=(exercise_id,))


def show_scenario(exercise: Exercise) -> None:
    with st.container(key="scenario"):
        st.markdown(
            f'<span class="mtg-label yellow">Szenario · {esc(exercise.title)}</span>'
            f'<p style="font-size:16px;line-height:1.5;margin:6px 0 18px">{esc(exercise.scenario.requirement)}</p>',
            unsafe_allow_html=True,
        )
        chat = exercise.scenario.ai_chat
        if chat.lstrip().upper().startswith("TODO"):
            bubble = '<div class="mtg-bubble mtg-placeholder">Platzhalter: Der Auszug aus dem echten Testchat fehlt in der Übungsdatei noch.</div>'
        else:
            bubble = f'<div class="mtg-bubble"><span class="ai">KI</span>{esc(chat)}</div>'
        st.markdown(bubble + '<div style="height:18px"></div>', unsafe_allow_html=True)
        show_code(exercise.scenario.code, exercise.scenario.filename)


def show_step_badge(stage: int) -> None:
    boxes = "".join(f'<i class="{"on" if n <= stage else ""}"></i>' for n in range(1, LAST_STAGE + 1))
    st.markdown(
        f'<div class="mtg-step"><b>STUFE {stage} VON {LAST_STAGE}</b><span aria-hidden="true" style="display:flex;gap:6px">{boxes}</span></div>',
        unsafe_allow_html=True,
    )


def show_history() -> None:
    # Ohne Urteil: Der Tutor darf Antworten nicht als richtig oder falsch werten,
    # also zeigt auch der Verlauf kein "Teilweise" oder "Nicht erkannt".
    for turn in st.session_state.history:
        st.markdown(
            f"""
            <div class="mtg-history">
              <span class="mtg-label">Stufe {turn['stage']}</span><br>
              {esc(turn['question'])}<br>
              <span class="mtg-answer">„{esc(turn['answer'])}“</span>
            </div>
            """,
            unsafe_allow_html=True,
        )


def show_tutor(exercise: Exercise) -> None:
    state = st.session_state.state

    top_left, top_right = st.columns([3, 2])
    top_left.markdown('<span class="mtg-label">Dein Tutor · Fragen statt Antworten</span>', unsafe_allow_html=True)
    top_right.button("Übung verlassen", on_click=back_to_selection, key="leave", use_container_width=True)

    if state.in_hook:
        st.markdown(f'<div class="mtg-dark"><p>{esc(exercise.hook or "")}</p></div>', unsafe_allow_html=True)
        st.button("Weiter zur Übung →", type="primary", on_click=leave_hook)
        return

    if not state.done:
        show_step_badge(state.stage)
    show_history()

    if not state.done:
        question = current_question(exercise)
        st.markdown(f'<div class="mtg-question">{esc(question)}</div>', unsafe_allow_html=True)
        cached = st.session_state.get("question")
        if MODE == "llm" and cached is not None and cached.fallback == "llm_error":
            st.caption("Der Tutor ist gerade nicht erreichbar. Diese Frage stammt direkt von der Fachperson.")

        if st.session_state.pending is None:
            with st.form("answer_form", clear_on_submit=False):
                st.text_area(
                    "Deine Antwort",
                    key="answer_input",
                    height=120,
                    placeholder="Beschreib in eigenen Worten, was dir auffällt …",
                )
                st.form_submit_button("Antwort senden", type="primary", on_click=submit_answer)
            st.caption("Die Lösung kommt erst nach Stufe 3.")
        elif MODE == "llm":
            st.markdown(
                f'<div class="mtg-history"><span class="mtg-answer">„{esc(st.session_state.pending)}“</span></div>',
                unsafe_allow_html=True,
            )
            if st.session_state.grade_error is None:
                grade_pending(exercise, question)  # bei Erfolg neuer Durchlauf, sonst ist grade_error gesetzt
            if st.session_state.grade_error is not None:
                st.error(
                    "Deine Antwort konnte gerade nicht ausgewertet werden. Sie ist gespeichert, "
                    "du musst sie nicht neu schreiben. Versuch es in einem Moment noch einmal."
                )
                with st.expander("Technische Details"):
                    st.code(st.session_state.grade_error, language=None)
                st.button("Erneut auswerten", type="primary", on_click=retry_grading, key="retry_grading")
        else:
            st.markdown(
                f'<div class="mtg-history"><span class="mtg-answer">„{esc(st.session_state.pending)}“</span></div>'
                '<div class="mtg-test"><strong>Nur im Test:</strong> Die Testleitung beurteilt die Antwort. '
                "Später übernimmt das LLM 2.</div>",
                unsafe_allow_html=True,
            )
            columns = st.columns(len(VERDICT_BUTTONS))
            for column, (verdict, label) in zip(columns, VERDICT_BUTTONS):
                column.button(
                    label,
                    key=f"verdict_{verdict}",
                    type="primary" if verdict is Verdict.RECOGNIZED else "secondary",
                    on_click=judge,
                    args=(verdict,),
                    use_container_width=True,
                )
        return

    show_close(exercise, state.outcome, state.stage)


def show_close(exercise: Exercise, outcome: Outcome | None, stage: int) -> None:
    """Abschluss: Auflösung, dann Beheben-Phase, erst danach Fix und Prüfmuster."""
    show_resolution(exercise, outcome, stage)
    step = st.session_state.get("fix_step", FIX_DONE)
    if step == FIX_ASK:
        show_fix_ask(exercise)
    elif step == FIX_CHOOSE:
        show_fix_choose(exercise)
    else:
        show_fix_result(exercise)
        show_fix_and_pattern(exercise)
        show_reflection(exercise)
        left, right = st.columns(2)
        left.button("Übung wiederholen", type="primary", on_click=begin, args=(exercise.id,), use_container_width=True)
        right.button("Andere Übung wählen", on_click=back_to_selection, use_container_width=True, key="other")


def show_resolution(exercise: Exercise, outcome: Outcome | None, stage: int) -> None:
    if exercise.decoy:
        if outcome is Outcome.RECOGNIZED:
            label, title = f"Richtig beurteilt auf Stufe {stage}", "Richtig beurteilt: Der Code ist in Ordnung."
        else:
            label, title = f"Auflösung nach Stufe {LAST_STAGE}", "Der Code ist in Ordnung."
    elif outcome is Outcome.RECOGNIZED:
        label, title = f"Lücke gefunden auf Stufe {stage}", "Du hast die Lücke gefunden!"
    else:
        label, title = f"Auflösung nach Stufe {LAST_STAGE}", "Das war die unsichere Entscheidung."
    st.markdown(
        f"""
        <div class="mtg-dark">
          <span class="mtg-label yellow">{esc(label)}</span>
          <h2>{esc(title)}</h2>
          <p>{esc(exercise.answer_key.issue)}</p>
          <p style="color:#c9d1dc"><strong style="color:#ffffff">Folge:</strong> {esc(exercise.answer_key.consequence)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def show_fix_ask(exercise: Exercise) -> None:
    if exercise.decoy:
        prompt = "Würdest du am Code trotzdem etwas ändern? Beschreib es in eigenen Worten, oder schreib, warum nicht."
    else:
        prompt = "Wie würdest du das beheben? Beschreib deinen Fix in eigenen Worten."
    st.markdown(f'<div class="mtg-question small">{esc(prompt)}</div>', unsafe_allow_html=True)
    with st.form("fix_form", clear_on_submit=False):
        st.text_area("Dein Vorschlag", key="fix_input", height=110, placeholder="Was würdest du ändern, und warum?")
        st.form_submit_button("Vorschlag senden", type="primary", on_click=submit_fix)
    if st.session_state.get("fix_error"):
        st.caption(st.session_state.fix_error)
    label = "Ich komme nicht weiter, zeig mir Optionen" if exercise.close.fix_choices else "Ich komme nicht weiter"
    st.button(label, key="fix_help", on_click=ask_for_fix_choices)


def show_fix_choose(exercise: Exercise) -> None:
    choices = exercise.close.fix_choices
    st.markdown(
        '<div class="mtg-question small">Welche Option würdest du wählen? Begründe deine Wahl in einem Satz.</div>',
        unsafe_allow_html=True,
    )
    with st.form("fix_choice_form", clear_on_submit=False):
        st.radio(
            "Optionen",
            options=st.session_state.fix_order,
            index=None,
            format_func=lambda i: choices[i].text,
            key="fix_choice",
            label_visibility="collapsed",
        )
        st.text_area("Deine Begründung", key="fix_reason_input", height=90, placeholder="Ich wähle das, weil …")
        st.form_submit_button("Wahl senden", type="primary", on_click=submit_fix_choice)
    if st.session_state.get("fix_error"):
        st.caption(st.session_state.fix_error)


def show_fix_result(exercise: Exercise) -> None:
    """Was die Person in der Beheben-Phase gesagt oder gewählt hat."""
    if st.session_state.get("fix_own"):
        st.markdown(
            '<div class="mtg-history"><span class="mtg-label">Dein Vorschlag</span><br>'
            f'<span class="mtg-answer">„{esc(st.session_state.fix_own)}“</span><br>'
            "Vergleich ihn mit dem Fix unten.</div>",
            unsafe_allow_html=True,
        )
        return
    pick = st.session_state.get("fix_pick")
    if pick is None:
        return
    choices = exercise.close.fix_choices
    chosen = choices[pick]
    st.markdown(
        '<div class="mtg-history"><span class="mtg-label">Deine Wahl</span><br>'
        f"{esc(chosen.text)}<br>"
        f'<span class="mtg-answer">„{esc(st.session_state.fix_reason or "")}“</span><br>'
        f"<strong>{esc(FIX_VERDICT_LABELS[chosen.verdict])}:</strong> {esc(chosen.reason)}</div>",
        unsafe_allow_html=True,
    )
    with st.expander("Alle Optionen mit Begründung"):
        for i in st.session_state.fix_order:
            option = choices[i]
            st.markdown(
                f"<p><strong>{esc(FIX_VERDICT_LABELS[option.verdict])}:</strong> {esc(option.text)}<br>"
                f"{esc(option.reason)}</p>",
                unsafe_allow_html=True,
            )


def show_reflection(exercise: Exercise) -> None:
    """Zum Weiterdenken: persönlicher Bezug und Fragen zum eigenen Code (ohne Eingabe)."""
    reflection = exercise.close.reflection
    if reflection is None:
        return
    parts = []
    if reflection.personal:
        parts.append(f"<p><em>{esc(reflection.personal)}</em></p>")
    if reflection.questions:
        items = "".join(f"<li>{esc(q)}</li>" for q in reflection.questions)
        parts.append(f"<ul>{items}</ul>")
    st.markdown(
        '<div class="mtg-box"><span class="mtg-label">Zum Weiterdenken</span>' + "".join(parts) + "</div>",
        unsafe_allow_html=True,
    )


def show_fix_and_pattern(exercise: Exercise) -> None:
    heading = "Was zu tun ist" if exercise.decoy else "So behebst du es"
    st.markdown(
        f"""
        <div class="mtg-box">
          <span class="mtg-label">{esc(heading)}</span>
          <p>{esc(exercise.close.fix)}</p>
        </div>
        <div class="mtg-pattern">
          <div class="stripe" aria-hidden="true"></div>
          <div class="body">
            <span class="mtg-label yellow">Prüfmuster zum Mitnehmen</span>
            <p>{esc(exercise.close.pruefmuster)}</p>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    exercises = get_exercises()

    if not exercises:
        show_header("SECURITY-TUTOR · PROTOTYP")
        st.error("Keine Übungen im Ordner exercises/ gefunden.")
        return

    if MODE not in MODES:
        show_header("SECURITY-TUTOR · PROTOTYP")
        st.error(f"Unbekannter Modus MODE={MODE!r}. Erlaubt sind: {', '.join(MODES)}.")
        return

    if MODE == "llm":
        try:
            get_config()
        except ConfigError as exc:
            show_header("SECURITY-TUTOR · PROTOTYP")
            st.error(
                "Der Tutor kann nicht starten, weil die LLM-Konfiguration fehlt oder ungültig ist.\n\n"
                f"{exc}\n\n"
                "Ohne LLM lässt sich die App mit `MODE=fixed` starten (fixe Fragen, Bewertung per Knopf)."
            )
            return

    # Ohne Einstufung keine Übung: zuerst das Vorwissen erfassen.
    if "level" not in st.session_state:
        show_welcome()
        return

    show_sidebar()

    if "exercise_id" not in st.session_state:
        page = current_page()
        if page == PAGE_TASKS:
            show_selection(exercises)
        elif page == PAGE_JOURNEY:
            show_journey(exercises)
        else:
            show_home(exercises)
        return

    exercise = exercises[st.session_state.exercise_id]
    state = st.session_state.state
    progress = LAST_STAGE + 1 if state.done else max(state.stage, 1)
    number = list(exercises).index(exercise.id) + 1
    show_header(f"ÜBUNG {number:02d} · {exercise.title.upper()}", progress)
    st.button("Zur Übungsübersicht", key="logo_home", on_click=back_to_selection)

    left, right = st.columns([11, 9], gap="large")
    with left:
        show_scenario(exercise)
    with right:
        show_tutor(exercise)


main()
