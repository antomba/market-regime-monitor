market-regime-monitor/
│
├── data/
│   ├── latest.json        ← ТЕКУЩИЙ СИГНАЛ (для бота)
│   └── history.sqlite     ← ИСТОРИЯ (SQLite, daily upserts)
│
├── scripts/
│   └── build_signals.py   ← Python: данные + правила из видео
│
├── tests/
│   └── test_rules.py      ← unit-тесты правил и миграции SQLite
│
├── docs/                  ← GitHub Pages
│   ├── index.html
│   ├── app.js
│   └── data/              ← копия latest.json + history.sqlite для сайта
│
├── .github/workflows/
│   └── daily.yml          ← daily update (15:00 UTC, будни)
│
├── requirements.txt
└── README.md              ← правила сигналов и допущения

Поток данных:

  Yahoo Finance (VIX, VIX9D/3M/6M, SPX, HYG, JNK, S&P 500 highs/lows)
  S&P 500 member list (GitHub datasets)
  FRED (DGS3MO … DGS30)
          │
          ▼
  scripts/build_signals.py
    ├── правила: vix_level, multi_vix, junk_bonds (hyg/jnk), spx_vs_credit,
    │            nhnl, spx_long_term, yield_curve
    └── events:  multi_vix_reentry, nhnl_spike_bounce
          │
          ▼
  data/ + docs/data/  →  latest.json, history.sqlite  →  docs/app.js (дашборд)
