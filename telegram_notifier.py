"""Envío de mensajes a Telegram (HTML)."""
import html
import logging
from datetime import datetime
from typing import Any, Dict

import requests

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

logger = logging.getLogger(__name__)
esc = html.escape


def send(message: str) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("⚠️ Faltan TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": message, "parse_mode": "HTML",
                  "disable_web_page_preview": True},
            timeout=10,
        )
        r.raise_for_status()
        return True
    except Exception as e:
        logger.error(f"❌ Telegram: {e}")
        return False


def _fmt(p: float) -> str:
    if p >= 100: return f"{p:,.2f}"
    if p >= 1: return f"{p:.4f}"
    if p >= 0.01: return f"{p:.5f}"
    return f"{p:.8f}"


def _base(sym: str) -> str:
    return esc(sym.replace("-USDT", ""))


def send_startup(cfg_line: str) -> bool:
    return send("🚀 <b>Pre-Pump Scanner BingX v2.1 iniciado</b>\n"
                f"🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n{esc(cfg_line)}")


def send_candidate(r: Dict[str, Any], wait_candles: int) -> bool:
    """Paso 1: candidato. NO es entrada."""
    emoji = "🟢" if r["side"] == "LONG" else "🔴"
    lines = [
        f"👀 {emoji} <b>CANDIDATO {r['side']} {_base(r['symbol'])}/USDT</b> — Score <b>{r['score']:.0f}</b>",
        f"💵 {_fmt(r['price'])} · Vol {r['rel_vol']:.1f}x · 1h {r['ret_1h']:+.2f}% · 4h {r['ret_4h']:+.2f}%",
    ]
    if r.get("oi_change") is not None:
        lines.append(f"📈 OI {r['oi_change']:+.1f}%" + (f" · ⛽ Funding {r['funding'] * 100:+.4f}%" if r.get("funding") is not None else ""))
    lines += [""] + [f"  • {esc(n)}" for n in r["notes"]]
    lines += ["", f"⏳ <b>Aún NO entrar.</b> Vigilo pullback o continuación en 5m durante {wait_candles * 5} min; "
                  "si se confirma te envío ENTRADA CONFIRMADA."]
    return send("\n".join(lines))


def send_entry(e: Dict[str, Any]) -> bool:
    """Paso 2: entrada confirmada."""
    emoji = "🟢" if e["side"] == "LONG" else "🔴"
    kind = "Pullback con rechazo" if e["kind"] == "PULLBACK" else "Continuación con volumen"
    lines = [
        f"✅ {emoji} <b>ENTRADA CONFIRMADA {e['side']} {_base(e['symbol'])}/USDT</b>",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"🧩 {kind} · Score {e['score']:.0f} ({e['band']})",
        f"💵 Entrada: <code>{_fmt(e['price'])}</code>",
        f"🛑 SL: <code>{_fmt(e['sl'])}</code> ({e['risk_pct']:.2f}%)",
        f"🎯 TP1 (cierra 50% + SL a BE): <code>{_fmt(e['tp1'])}</code>",
        f"🏁 TP2: <code>{_fmt(e['tp2'])}</code>",
        f"⚖️ Nocional sugerido: <b>{e['notional_pct']:.0f}%</b> de la cuenta (riesgo fijo por operación)",
    ]
    if e.get("wide"):
        lines.append("⚠️ Stop ancho: tamaño reducido a la mitad")
    lines.append(f"₿ BTC 15m: {e['btc_15m']:+.2f}%")
    lines.append(f"🕐 {datetime.now().strftime('%H:%M:%S')} · señal informativa, no ejecuta órdenes")
    return send("\n".join(lines))


def send_cancel(symbol: str, side: str, status: str, reason: str) -> bool:
    icon = "🚫" if status == "cancel" else "⌛"
    word = "CANCELADO" if status == "cancel" else "EXPIRADO"
    return send(f"{icon} <b>{word} {side} {_base(symbol)}</b>: {esc(reason)}. No entrar.")
