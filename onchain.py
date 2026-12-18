"""Seguridad on-chain: liquidez DEX (DexScreener), contrato (GoPlus) y Trust Score 0-100.

Solo cubre tokens EVM. Si el token no existe en un DEX, o su cadena no es compatible, no se
inventa nada: devuelve None y el resto del análisis sigue igual.
"""
import logging
import time

import requests

from config import (DEX_PRICE_TOLERANCE_PCT, MAX_TAX_PCT, MAX_TOKEN_AGE_DAYS, MIN_DEX_LIQUIDITY_USD,
                    MIN_LIQ_MC_RATIO_PCT, MIN_TRUST_SCORE)

logger = logging.getLogger(__name__)

DEXSCREENER_SEARCH = "https://api.dexscreener.com/latest/dex/search"
GOPLUS_URL = "https://api.gopluslabs.io/api/v1/token_security/{chain_id}"
# Nombre de cadena de DexScreener -> chain_id de GoPlus. Solana no está soportada por GoPlus.
GOPLUS_CHAIN_IDS = {"ethereum": "1", "bsc": "56", "polygon": "137", "arbitrum": "42161",
                    "base": "8453", "optimism": "10", "avalanche": "43114"}
DEAD = {"0x0000000000000000000000000000000000000000", "0x000000000000000000000000000000000000dead"}
DEX_TTL, SECURITY_TTL, MISS_TTL = 600, 6 * 3600, 600  # segundos en caché

_cache: dict = {}

def _cached(key, ttl: float, fetch):
    """Caché en memoria: evita repetir las mismas consultas cada escaneo (límites de las APIs gratuitas)."""
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < (ttl if hit[1] is not None else MISS_TTL):
        return hit[1]
    value = fetch()
    _cache[key] = (time.time(), value)
    return value

# ---------- DexScreener ----------

def _fetch_pairs(base: str) -> list:
    try:
        r = requests.get(DEXSCREENER_SEARCH, params={"q": base}, timeout=10)
        r.raise_for_status()
        return r.json().get("pairs") or []
    except Exception as e:
        logger.warning(f"DexScreener {base}: {type(e).__name__}")
        return []

def find_token(base: str, price: float):
    """Token EVM del DEX que corresponde a esta moneda. Mismo símbolo no implica mismo token,
    así que solo vale si el símbolo coincide y el precio se parece al del exchange."""
    groups: dict = {}
    for p in _cached(("dex", base), DEX_TTL, lambda: _fetch_pairs(base)):
        token = p.get("baseToken") or {}
        chain, address = p.get("chainId"), token.get("address")
        try:
            dex_price = float(p.get("priceUsd") or 0)
        except (TypeError, ValueError):
            dex_price = 0
        liquidity = (p.get("liquidity") or {}).get("usd") or 0
        if (str(token.get("symbol", "")).upper() != base.upper() or not chain or not address
                or not dex_price or not liquidity or not price
                or abs(dex_price / price - 1) * 100 > DEX_PRICE_TOLERANCE_PCT):
            continue
        groups.setdefault((chain, address.lower()), []).append(p)
    if not groups:
        return None
    (chain, address), pairs = max(groups.items(), key=lambda g: sum(p["liquidity"]["usd"] for p in g[1]))
    best = max(pairs, key=lambda p: p["liquidity"]["usd"])
    created = [p["pairCreatedAt"] for p in pairs if p.get("pairCreatedAt")]
    return {
        "chain": chain, "contract": address, "pair_url": best.get("url"),
        "liquidity_usd": sum(p["liquidity"]["usd"] for p in pairs),
        "volume_24h": sum((p.get("volume") or {}).get("h24") or 0 for p in pairs),
        "dex_market_cap": best.get("marketCap") or best.get("fdv"),
        "age_days": (time.time() * 1000 - min(created)) / 86_400_000 if created else None,
    }

# ---------- GoPlus ----------

def _flag(data: dict, key: str):
    """'1' -> True, '0' -> False, vacío o ausente -> None (desconocido: ni suma ni resta)."""
    value = data.get(key)
    return None if value in (None, "") else str(value) == "1"

def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

def parse_security(data: dict):
    """Normaliza la respuesta de GoPlus. None si GoPlus no conoce el token."""
    if not data or all(data.get(k) in (None, "") for k in ("is_honeypot", "is_open_source", "holder_count")):
        return None
    # Concentración: top 10 sin contratos (pools, vesting) ni direcciones de quema
    eoa = [h for h in data.get("holders") or []
           if str(h.get("is_contract")) != "1" and str(h.get("address", "")).lower() not in DEAD]
    top10 = sum(_num(h.get("percent")) or 0 for h in eoa[:10]) if eoa else None
    lp = data.get("lp_holders") or []
    locked = None
    if lp:
        locked = sum(_num(h.get("percent")) or 0 for h in lp
                     if h.get("is_locked") in (1, "1") or str(h.get("address", "")).lower() in DEAD)
    return {
        "honeypot": _flag(data, "is_honeypot"), "cannot_sell_all": _flag(data, "cannot_sell_all"),
        "airdrop_scam": _flag(data, "is_airdrop_scam"), "owner_change_balance": _flag(data, "owner_change_balance"),
        "mintable": _flag(data, "is_mintable"), "proxy": _flag(data, "is_proxy"),
        "open_source": _flag(data, "is_open_source"), "take_back_ownership": _flag(data, "can_take_back_ownership"),
        "slippage_modifiable": _flag(data, "slippage_modifiable"), "pausable": _flag(data, "transfer_pausable"),
        "blacklist": _flag(data, "is_blacklisted"),
        "buy_tax": _num(data.get("buy_tax")), "sell_tax": _num(data.get("sell_tax")),
        "holder_count": int(_num(data.get("holder_count")) or 0),
        "top10_pct": top10, "lp_locked_pct": locked,
    }

def _fetch_security(chain: str, contract: str):
    try:
        r = requests.get(GOPLUS_URL.format(chain_id=GOPLUS_CHAIN_IDS[chain]), timeout=15,
                         params={"contract_addresses": contract})
        r.raise_for_status()
        body = r.json()
        if body.get("code") not in (1, "1") and body.get("message") not in ("OK", "ok"):
            return None
        return parse_security((body.get("result") or {}).get(contract.lower()) or {})
    except Exception as e:
        logger.warning(f"GoPlus {chain}: {type(e).__name__}")
        return None

def trust_score(s: dict) -> int:
    """0-100. Solo puntúa lo que GoPlus sabe: un dato desconocido no cuenta como seguro."""
    if s["honeypot"] or s["cannot_sell_all"] or s["airdrop_scam"] or s["owner_change_balance"]:
        return 0
    score = 15 if s["open_source"] else 0
    if s["proxy"] is False:
        score += 10
    elif s["proxy"] and s["take_back_ownership"] is False:
        score += 5
    score += 15 if s["mintable"] is False else 0
    score += 10 if s["slippage_modifiable"] is False else 0
    score += 10 if s["pausable"] is False else 0
    if s["buy_tax"] is not None and s["sell_tax"] is not None:
        worst = max(s["buy_tax"], s["sell_tax"])
        score += 15 if worst < 0.05 else 10 if worst < 0.10 else -20 if worst > 0.20 else 0
    if s["top10_pct"] is not None:
        score += 15 if s["top10_pct"] < 0.30 else 5 if s["top10_pct"] < 0.50 else -15
    if s["lp_locked_pct"] is not None:
        score += 15 if s["lp_locked_pct"] > 0.80 else 10 if s["lp_locked_pct"] > 0.50 else -30 if s["lp_locked_pct"] < 0.01 else 0
    score += 5 if s["holder_count"] > 1000 else 3 if s["holder_count"] > 100 else 0
    return max(0, min(100, round(score)))

# ---------- API pública del módulo ----------

def lookup(base: str, price: float, market_cap=None):
    """Datos on-chain de la moneda, o None si no hay un token EVM equivalente en un DEX."""
    token = find_token(base, price)
    if not token:
        return None
    mc = market_cap or token["dex_market_cap"]
    token["liq_ratio"] = token["liquidity_usd"] / mc if mc else None
    token["security"] = token["trust_score"] = None
    if token["chain"] in GOPLUS_CHAIN_IDS:
        sec = _cached(("goplus", token["chain"], token["contract"]), SECURITY_TTL,
                      lambda: _fetch_security(token["chain"], token["contract"]))
        if sec:
            token["security"], token["trust_score"] = sec, trust_score(sec)
    return token

def assess(oc: dict):
    """Devuelve (riesgos graves, avisos, es_crítico). Los riesgos convierten la señal en TRAMPA."""
    risks, warnings = [], []
    sec, trust = oc.get("security"), oc.get("trust_score")
    if sec:
        if sec["honeypot"]:
            risks.append("Honeypot: el contrato impide vender")
        if sec["cannot_sell_all"]:
            risks.append("No permite vender todo el saldo")
        if sec["airdrop_scam"]:
            risks.append("Marcado como estafa de airdrop")
        if sec["owner_change_balance"]:
            risks.append("El dueño puede modificar saldos")
        if sec["sell_tax"] is not None and sec["sell_tax"] * 100 > MAX_TAX_PCT:
            risks.append(f"Impuesto de venta {sec['sell_tax'] * 100:.0f}%")
        if MIN_TRUST_SCORE and trust is not None and trust < MIN_TRUST_SCORE:
            risks.append(f"Trust Score muy bajo: {trust}/100")
        critical = bool(risks)
        taxes = [t for t in (sec["buy_tax"], sec["sell_tax"]) if t is not None]
        if taxes and max(taxes) > 0.10 and not any(r.startswith("Impuesto") for r in risks):
            warnings.append(f"Impuestos altos: compra {(sec['buy_tax'] or 0) * 100:.0f}% / venta {(sec['sell_tax'] or 0) * 100:.0f}%")
        if sec["open_source"] is False:
            warnings.append("Contrato sin verificar")
        if sec["mintable"]:
            warnings.append("Token mintable: pueden crear más")
        if sec["proxy"]:
            warnings.append("Contrato proxy: la lógica se puede cambiar")
        if sec["slippage_modifiable"]:
            warnings.append("Impuestos modificables por el dueño")
        if sec["pausable"]:
            warnings.append("Transferencias pausables")
        if sec["take_back_ownership"]:
            warnings.append("El dueño puede recuperar el control")
        if sec["blacklist"]:
            warnings.append("Tiene lista negra de direcciones")
        if sec["top10_pct"] is not None and sec["top10_pct"] > 0.50:
            warnings.append(f"Top 10 holders (sin contratos) controlan {sec['top10_pct'] * 100:.0f}%")
        if sec["lp_locked_pct"] is not None and sec["lp_locked_pct"] < 0.01:
            warnings.append("Liquidez DEX sin bloquear ni quemar")
    else:
        critical = False
    if oc["liquidity_usd"] < MIN_DEX_LIQUIDITY_USD:
        warnings.append(f"Liquidez DEX baja: ${oc['liquidity_usd']:,.0f}")
    if oc.get("liq_ratio") is not None and oc["liq_ratio"] * 100 < MIN_LIQ_MC_RATIO_PCT:
        warnings.append(f"Liquidez DEX = {oc['liq_ratio'] * 100:.2f}% del market cap")
    if oc.get("age_days") is not None and oc["age_days"] < MAX_TOKEN_AGE_DAYS:
        warnings.append(f"Par DEX creado hace {oc['age_days']:.1f} días")
    return risks, warnings, critical
