"""Envío de alertas a Telegram (HTML parse mode, seguro con caracteres raros)."""
import html
import logging
from datetime import datetime
from typing import Any, Dict

import requests

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

logger = logging.getLogger(__name__)
SEVERITY_EMOJI = {"LOW": "🟢", "MEDIUM": "🟡", "HIGH": "🟠", "CRITICAL": "🔴"}


def send_telegram(message: str) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("⚠️ Credenciales de Telegram no configuradas.")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        r = requests.post(url, json=payload, timeout=10)
        r.raise_for_status()
        logger.info("✅ Mensaje enviado a Telegram.")
        return True
    except Exception as e:
        logger.error(f"❌ Error enviando a Telegram: {e}")
        return False


def send_startup_message() -> bool:
    msg = (
        "🚀 <b>Bot Detector de Trampas de Liquidez iniciado</b>\n\n"
        f"🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        "Monitorizando: subidas sospechosas, baja liquidez, honeypots."
    )
    return send_telegram(msg)


def send_telegram_alert(data: Dict[str, Any]) -> bool:
    severity = data.get("severity", "MEDIUM")
    emoji = SEVERITY_EMOJI.get(severity, "⚪")
    esc = html.escape
    flags_text = "\n".join(f"  • {esc(f)}" for f in data.get("flags", []))
    msg = (
        f"{emoji} <b>ALERTA {severity} - TRAMPA DETECTADA</b> {emoji}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"💰 <b>{esc(data['name'])}</b> (${esc(data['symbol'])})\n"
        f"📈 Subida 24h: <b>+{data['price_change']:.2f}%</b>\n"
        f"🏦 Market Cap: <b>${data['market_cap']:,.0f}</b>\n"
        f"💧 Liquidez DEX: <b>${data['liquidity_usd']:,.0f}</b>\n"
        f"📊 Ratio Liq/MC: <b>{data['liquidity_ratio'] * 100:.2f}%</b>\n"
    )
    if data.get("futures_volume"):
        msg += f"🔮 Vol. Futuros: ${data['futures_volume']:,.0f}\n"
        msg += f"⚖️ Ratio Fut/Spot: <b>{data['futures_ratio']:.1f}x</b>\n"
    if data.get("chain"):
        msg += f"⛓️ Cadena: {esc(data['chain'].upper())}\n"
    if data.get("contract"):
        c = data["contract"]
        msg += f"📝 Contrato: <code>{esc(c)}</code>\n"
    msg += f"\n<b>🚩 Señales:</b>\n{flags_text}\n\n━━━━━━━━━━━━━━━━━━━━━\n🕐 {datetime.now().strftime('%H:%M:%S')}"
    if data.get("pair_url"):
        msg += f'\n🔗 <a href="{esc(data["pair_url"], quote=True)}">Ver en DexScreener</a>'
    return send_telegram(msg)
