# Video script — Sentry Agent Tracing demo (~75 s, English narration)

Format: screen recording, burned-in captions (like the Coquí OpenClaw video).
Upload to YouTube, embed in dev.to post (dev.to rejects direct mp4).

| Time | Screen | Narration |
|---|---|---|
| 0:00–0:08 | Demo page hero: 15,368 vs 3,213, −79.1% | "My agent said 'no alerts.' Sentry's trace showed five. This is El Coquí Avisador, a Puerto Rico hazard-watch agent." |
| 0:08–0:20 | Terminal: `python run.py` naive output, brief says "Sin alertas" | "Version one worked — brief delivered, quakes correct. But look at the trace." |
| 0:20–0:38 | Sentry Agents waterfall (naive): 3× fetch_usgs_quakes, token counts climbing 87→6,484, red NWS span | "It fetched USGS three times, stuffed raw GeoJSON into context on every step, and swallowed an NWS timeout — while five real alerts were active." |
| 0:38–0:55 | Fixed waterfall: one fetch, red error span + retry sibling, dedupe, compose | "The fix: summarize tool results, fetch once, dedupe, and retry the broken call. The error stays red in the trace — and the retry is right next to it." |
| 0:55–1:08 | Demo page side-by-side + fixed brief listing 5 alerts | "Same morning, same live data: 79 percent fewer input tokens, and a brief that tells the truth." |
| 1:08–1:15 | Conversations view + repo | "Every run is a Sentry conversation. Code's in the post. ¡Coquí!" |

Shots needed after DSN is configured:
1. Sentry Explore → Agents: naive + fixed waterfalls (also post screenshots)
2. Conversations list with coqui-naive-* / coqui-fixed-* rows
3. Terminal run + demo/index.html scroll
