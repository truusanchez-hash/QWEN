"""Mensajes de Telegram (formato HTML)."""
import html
import logging
import re

import requests

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

logger = logging.getLogger(__name__)
TITLES = {"PUMP": "🚀 PUMP CONFIRMADO", "TRAMPA": "⚠️ POSIBLE TRAMPA",
          "AGOTADO": "📉 Agotado", "DEBIL": "👀 Sin confirmar"}
SEVERITY_EMOJI = {"LOW": "🟢", "MEDIUM": "🟡", "HIGH": "🟠", "CRITICAL": "🔴"}

def send(text: str) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("Telegram sin configurar.")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", timeout=10,
            json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML",
                  "disable_web_page_preview": True})
        if not r.ok:
            logger.error(f"Telegram respondió {r.status_code}: {r.text[:200]}")
        return r.ok
    except requests.RequestException as e:
        logger.error(f"Error enviando a Telegram: {type(e).__name__}")  # la URL lleva el token
        return False

def plain(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text))

def _money(x: float) -> str:
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if x >= limit:
            return f"${x / limit:.1f}{suffix}"
    return f"${x:.0f}"

def trust_emoji(score: int) -> str:
    return "🟢" if score >= 70 else "🟡" if score >= 50 else "🟠" if score >= 30 else "🔴"

def _onchain_lines(s: dict) -> list:
    """Bloque de seguridad: Trust Score, contrato, liquidez DEX e impuestos."""
    oc, trust = s.get("onchain"), s.get("trust_score")
    sev = s.get("severity", "LOW")
    head = f"{SEVERITY_EMOJI[sev]} Riesgo {sev}"
    if trust is not None:
        head += f" · 🔐 Trust Score {trust_emoji(trust)} {trust}/100"
    lines = [head]
    if not oc:
        return lines
    lines.append(f"⛓️ {html.escape(oc['chain'].upper())} · <code>{html.escape(oc['contract'])}</code>")
    dex = f"💧 Liquidez DEX {_money(oc['liquidity_usd'])}"
    if oc.get("liq_ratio"):
        dex += f" ({oc['liq_ratio'] * 100:.1f}% del MC)"
    if oc.get("age_days") is not None:
        dex += f" · par de {oc['age_days']:.1f} días"
    lines.append(dex)
    sec = oc.get("security")
    if sec:
        taxes = ""
        if sec["buy_tax"] is not None and sec["sell_tax"] is not None:
            taxes = f"Impuestos {sec['buy_tax'] * 100:.1f}% compra / {sec['sell_tax'] * 100:.1f}% venta · "
        lines.append(f"🔍 {taxes}{sec['holder_count']:,} holders" + (" · código abierto" if sec["open_source"] else ""))
    return lines

def format_signal(s: dict) -> str:
    rvol = f"{s['rvol']:.1f}x lo normal" if s["rvol"] else "sin historial"
    lines = [
        f"<b>{TITLES[s['kind']]}: {html.escape(s['base'])}</b>  ({s['score']}/100)",
        f"💵 Precio: {s['price']:.8g}  ({s['main'].label})",
        f"📈 24h {s['change_24h']:+.1f}% · 1h {s['chg_1h']:+.1f}% · 15m {s['chg_15m']:+.1f}%",
        f"🔊 Volumen 1h: {rvol} · 24h {_money(s['volume_usd'])}",
        f"📖 Libro ±2%: compras {_money(s['bid_usd'])} / ventas {_money(s['ask_usd'])} · spread {s['spread_pct']:.2f}%",
        f"📍 {s['from_high']:+.1f}% del máximo 24h · {s['vs_vwap']:+.1f}% vs VWAP 3h",
    ]
    extra = []
    if s["market_cap"]:
        extra.append(f"🏦 MC {_money(s['market_cap'])}")
    if s["funding"] is not None:
        extra.append(f"💸 Funding {s['funding'] * 100:+.3f}%")
    if s["atr_pct"]:
        extra.append(f"⚡ Volatilidad 1h {s['atr_pct']:.1f}%")
    if extra:
        lines.append(" · ".join(extra))
    lines += _onchain_lines(s)
    if s["confirmed"]:
        lines.append("✅ Con volumen en MEXC y BingX")
    lines += [f"🚨 {html.escape(r)}" for r in s["risks"]] + [f"⚠️ {html.escape(w)}" for w in s["warnings"]]
    links = [f'<a href="{t.url}">{t.label}</a>' for t in s["markets"]]
    pair_url = (s.get("onchain") or {}).get("pair_url")
    if pair_url:
        links.append(f'<a href="{html.escape(pair_url, quote=True)}">DexScreener</a>')
    lines.append("🛒 " + " · ".join(links))
    return "\n".join(lines)

def format_summary(signals: list, stats: str) -> str:
    top = sorted(signals, key=lambda s: (s["kind"] == "PUMP", s["score"]), reverse=True)[:10]
    lines = ["<b>🏆 Pumps del día</b>"]
    lines += [f"{i}. <b>{html.escape(s['base'])}</b> {s['change_24h']:+.0f}% · {s['score']}/100 · {TITLES[s['kind']]}"
              + (f" · 🔐 {s['trust_score']}" if s.get("trust_score") is not None else "")
              for i, s in enumerate(top, 1)] or ["Ahora mismo no hay candidatas."]
    return "\n".join(lines + ["", stats])

def startup_message(dashboard_url: str = "") -> str:
    lines = ["🤖 <b>Bot de pumps MEXC/BingX iniciado</b>",
             "✅ Volumen, libro de órdenes y funding",
             "✅ Seguridad on-chain: GoPlus + Trust Score + liquidez DEX",
             "✅ Resultados medidos con velas reales"]
    if dashboard_url:
        lines.append(f"🌐 Dashboard: {html.escape(dashboard_url)}")
    return "\n".join(lines)
