"use strict";

const REFRESH_MS = 30000;
const KIND = { PUMP: "Pump confirmado", TRAMPA: "Posible trampa", AGOTADO: "Agotado", DEBIL: "Sin confirmar" };
const SEV = { LOW: "Bajo", MEDIUM: "Medio", HIGH: "Alto", CRITICAL: "Crítico" };
const OUTCOME = { TP: "Objetivo", SL: "Stop", NINGUNO: "Sin tocar ninguno" };

const $ = (id) => document.getElementById(id);
const price = new Intl.NumberFormat("es-ES", { maximumSignificantDigits: 6 });
const when = new Intl.DateTimeFormat("es-ES", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

// Todo el texto va con textContent: los nombres de tokens vienen de fuera y nunca se interpretan como HTML.
function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
}

function cell(row, content, className) {
    const td = el("td", className);
    if (content instanceof Node) td.appendChild(content);
    else if (content !== undefined) td.textContent = content;
    row.appendChild(td);
    return td;
}

const pct = (value, digits = 1) => (value === null || value === undefined ? "–" : `${value > 0 ? "+" : ""}${value.toFixed(digits)}%`);
const tone = (value) => (value > 0 ? "up" : value < 0 ? "down" : "");

function gauge(score) {
    if (score === null || score === undefined) return el("span", "none", "Sin datos on-chain");
    const level = score >= 70 ? "ok" : score >= 50 ? "mid" : score >= 30 ? "low" : "bad";
    const wrap = el("div", `gauge g-${level}`);
    wrap.title = `Trust Score ${score} de 100`;
    const segs = el("span", "segs");
    const filled = Math.ceil(score / 20);
    for (let i = 0; i < 5; i++) segs.appendChild(el("i", i < filled ? "on" : ""));
    wrap.append(segs, el("b", "", String(score)));
    return wrap;
}

function outcome(s) {
    if (s.done === 1) {
        const wrap = el("span");
        wrap.append(el("span", `out-${s.outcome}`, OUTCOME[s.outcome] || s.outcome), el("span", `${tone(s.ret_24h)}`, ` ${pct(s.ret_24h)}`));
        return wrap;
    }
    return el("span", "none", s.done === 2 ? "Sin datos" : "Pendiente");
}

function renderSignals(list) {
    const body = $("rows");
    body.replaceChildren();
    $("empty").hidden = list.length > 0;
    for (const s of list) {
        const tr = el("tr", s.severity ? `sev-${s.severity}` : "");
        const token = el("span", "token", s.base);
        token.appendChild(el("span", "venue", s.chain ? `${s.exchange} · ${s.chain}` : s.exchange));
        cell(tr, when.format(new Date(s.ts * 1000)), "when");
        cell(tr, token);
        cell(tr, KIND[s.kind] || s.kind, `kind kind-${s.kind}`);
        cell(tr, String(s.score), "r");
        cell(tr, gauge(s.trust_score));
        cell(tr, s.severity ? SEV[s.severity] : "–", s.severity ? `sev sev-t-${s.severity}` : "none");
        cell(tr, price.format(s.price), "r");
        cell(tr, outcome(s));
        const flags = cell(tr, s.flags || "Sin avisos", "flags");
        if (s.flags) flags.title = s.flags;
        body.appendChild(tr);
    }
}

function renderStats(st) {
    $("s-total").textContent = st.total;
    $("s-total-note").textContent = `${st.last_24h} en las últimas 24 h`;
    $("s-hit").textContent = st.pump_hit_pct === null ? "–" : `${st.pump_hit_pct}%`;
    $("s-hit-note").textContent = st.pump_evaluated
        ? `de ${st.pump_evaluated} medidos · el stop saltó en ${st.pump_stop_pct}%`
        : "aún sin pumps medidos";
    $("s-trust").textContent = st.avg_trust === null ? "–" : st.avg_trust;
    $("s-crit").textContent = st.critical_24h;

    $("results-hint").textContent =
        `Objetivo: +${st.take_profit_pct}% antes que -${st.stop_loss_pct}%, en las 24 h siguientes a cada señal. ` +
        "Si los pumps no salen claramente mejor que las trampas, sube MIN_SCORE o MIN_RVOL.";
    const body = $("results-rows");
    body.replaceChildren();
    $("results-empty").hidden = st.results.length > 0;
    for (const r of st.results) {
        const tr = el("tr");
        cell(tr, KIND[r.kind] || r.kind, `kind kind-${r.kind}`);
        cell(tr, String(r.n), "r");
        cell(tr, `${(r.tp * 100 / r.n).toFixed(0)}%`, "r");
        cell(tr, `${(r.sl * 100 / r.n).toFixed(0)}%`, "r");
        for (const key of ["ret_1h", "ret_4h", "ret_24h", "max_up", "max_down"]) {
            cell(tr, pct(r[key]), `r ${tone(r[key])}`);
        }
        body.appendChild(tr);
    }
}

const minutes = (m) => (m === null || m === undefined ? "–" : m < 90 ? `${Math.round(m)} min` : `${(m / 60).toFixed(1)} h`);

function renderRealistic(st) {
    $("real-hint").textContent =
        `Entrando ${st.entry_delay_min} min después del aviso, con costes de ${st.round_trip_cost_pct}% entre compra y venta, ` +
        `objetivo +${st.take_profit_pct}% y stop -${st.stop_loss_pct}%. «±» es el margen de error al 95 %: ` +
        "si el rango incluye el 0, todavía no hay ventaja demostrada.";
    const body = $("real-rows");
    body.replaceChildren();
    $("real-empty").hidden = st.realistic.length > 0;
    for (const r of st.realistic) {
        const tr = el("tr");
        cell(tr, KIND[r.kind] || r.kind, `kind kind-${r.kind}`);
        cell(tr, String(r.n), "r");
        cell(tr, `${r.tp.toFixed(0)}%`, "r");
        cell(tr, `${r.sl.toFixed(0)}%`, "r");
        const margin = r.pnl_ci === null ? "" : ` ± ${r.pnl_ci.toFixed(1)}`;
        cell(tr, `${pct(r.pnl)}${margin}`, `r ${tone(r.pnl)}`);
        cell(tr, pct(r.ret_24h), `r ${tone(r.ret_24h)}`);
        cell(tr, pct(r.btc_24h), `r ${tone(r.btc_24h)}`);
        cell(tr, pct(r.alpha_24h), `r ${tone(r.alpha_24h)}`);
        cell(tr, minutes(r.t_max_min), "r");
        cell(tr, minutes(r.t_min_min), "r");
        body.appendChild(tr);
    }
}

async function getJSON(url) {
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error(`${url} respondió ${response.status}`);
    return response.json();
}

async function refresh() {
    const query = new URLSearchParams();
    if ($("f-kind").value) query.set("kind", $("f-kind").value);
    if ($("f-sev").value) query.set("severity", $("f-sev").value);
    const status = $("refresh");
    try {
        const [stats, signals] = await Promise.all([getJSON("/api/stats"), getJSON(`/api/signals?${query}`)]);
        renderStats(stats);
        renderRealistic(stats);
        renderSignals(signals);
        status.className = "refresh";
        status.textContent = `Actualizado a las ${new Date().toLocaleTimeString("es-ES")}`;
    } catch (error) {
        status.className = "refresh err";
        status.textContent = "No se pudo actualizar. Se reintentará en 30 segundos.";
        console.error(error);
    }
}

$("f-kind").addEventListener("change", refresh);
$("f-sev").addEventListener("change", refresh);
refresh();
setInterval(refresh, REFRESH_MS);
