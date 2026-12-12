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


def send_startup(cfg_line: str) -> bool:
    return send("🚀 <b>Pre-Pump Scanner BingX v2 iniciado</b>\n"
                f"🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n{esc(cfg_line)}")


def send_signal(r: Dict[str, Any]) -> bool:
    emoji = "🟢" if r["side"] == "LONG" else "🔴"
    base = r["symbol"].replace("-USDT", "")
    lines = [
        f"{emoji} <b>{r['side']} {esc(base)}/USDT</b> — Score <b>{r['score']:.0f}/100</b>",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"💵 Precio: <code>{_fmt(r['price'])}</code>",
        f"📊 Vol relativo: <b>{r['rel_vol']:.1f}x</b> | 1h {r['ret_1h']:+.2f}% | 4h {r['ret_4h']:+.2f}%",
    ]
    if r.get("oi_change") is not None:
        lines.append(f"📈 OI: {r['oi_change']:+.1f}%")
    if r.get("funding") is not None:
        lines.append(f"⛽ Funding: {r['funding'] * 100:+.4f}%")
    lines += ["", "<b>🚩 Señales:</b>"] + [f"  • {esc(n)}" for n in r["notes"]]
    lines += [
        "",
        f"🛑 SL: <code>{_fmt(r['sl'])}</code> ({r['risk_pct']:.2f}%)",
        f"🎯 TP1: <code>{_fmt(r['tp1'])}</code> | TP2: <code>{_fmt(r['tp2'])}</code>",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"🕐 {datetime.now().strftime('%H:%M:%S')} · señal informativa, no ejecuta órdenes",
    ]
    return send("\n".join(lines))
