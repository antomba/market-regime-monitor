const labelMap = {
  vix_level: "VIX",
  multi_vix: "Multi-VIX",
  junk_bonds: "Junk Bonds",
  hyg_trend: "· HYG Trend",
  jnk_trend: "· JNK Trend",
  spx_vs_credit: "SPX vs Junk Bonds",
  nhnl: "New Highs / New Lows",
  spx_long_term: "SPX Long Term",
  yield_curve: "Treasury Yield Curve"
};

const tooltipMap = {
  vix_level: "Below 15 bullish, above 15 bearish",
  multi_vix: "9-day, 30-day, 3-month and 6-month VIX in normal order = bullish; short-term above long-term = bearish",
  junk_bonds: "HYG and JNK: both moving averages (22/50-day) rising with price above them = bullish; falling with price below = bearish; sideways = neutral",
  hyg_trend: "HYG: 22/50-day EMA direction and price vs EMAs",
  jnk_trend: "JNK: 22/50-day EMA direction and price vs EMAs",
  spx_vs_credit: "SPX lagging junk bonds = bullish (tends to catch up); running ahead = bearish",
  nhnl: "S&P 500 stocks at new 20-day highs vs new 20-day lows",
  spx_long_term: "Direction of the 22-week EMA on completed weekly bars",
  yield_curve: "3-month vs 2Y–30Y Treasuries: above 30Y = inverted, above any other = partly inverted"
};

const eventLabels = {
  multi_vix_reentry: "Multi-VIX: short-term volatility dropped back below long-term",
  nhnl_spike_bounce: "NH/NL spike bounce: highs minus lows back above the -500 line"
};

const GREEN = "bg-emerald-400/15 text-emerald-100 border-emerald-300/40";
const AMBER = "bg-amber-400/15 text-amber-100 border-amber-300/40";
const ORANGE = "bg-orange-400/15 text-orange-100 border-orange-300/40";
const GREY = "bg-slate-300/10 text-slate-100 border-white/20";

const statusClassMap = {
  bullish: GREEN,
  // SPX behind junk bonds is the bullish reading, ahead of them the bearish one.
  underperforms: GREEN,
  normal: GREEN,
  neutral: AMBER,
  "partly inverted": AMBER,
  bearish: ORANGE,
  overperforms: ORANGE,
  inverted: ORANGE,
  "missing data": GREY
};

const pretty = value => value.replace(/-/g, " ").replace(/\b\w/g, c => c.toUpperCase());

fetch("data/latest.json")
  .then(r => r.json())
  .then(d => {
    const tbody = document.querySelector("#table tbody");
    document.getElementById("date").innerText = d.date;

    Object.entries(d.signals).forEach(([key, value], index) => {
      const row = document.createElement("tr");
      row.className = "border-b border-white/10";
      row.style.animation = "fadeInUp 400ms ease both";
      row.style.animationDelay = `${index * 60}ms`;

      const nameCell = document.createElement("td");
      const isSub = key === "hyg_trend" || key === "jnk_trend";
      nameCell.className = `py-3 pr-4 ${isSub ? "pl-4 text-slate-400" : "text-slate-200"}`;
      nameCell.innerText = labelMap[key] || key;
      nameCell.title = tooltipMap[key] || "Signal definition";

      const statusCell = document.createElement("td");
      const status = document.createElement("span");
      status.className = `inline-flex items-center rounded-full border px-3 py-1 text-xs font-semibold uppercase tracking-[0.2em] ${statusClassMap[value] || GREY}`;
      status.innerText = pretty(value);
      statusCell.appendChild(status);

      row.appendChild(nameCell);
      row.appendChild(statusCell);
      tbody.appendChild(row);
    });

    const active = Object.entries(d.events || {}).filter(([, on]) => on);
    const eventsEl = document.getElementById("events");
    if (eventsEl && active.length) {
      eventsEl.innerHTML = "";
      active.forEach(([key]) => {
        const li = document.createElement("li");
        li.innerText = eventLabels[key] || key;
        eventsEl.appendChild(li);
      });
      eventsEl.parentElement.hidden = false;
    }
  });
