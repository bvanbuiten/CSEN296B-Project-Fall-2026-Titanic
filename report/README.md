# Final report

- `Final_Report.pdf`: exported from the **Final Report** tab of the team Google Doc, without the team's checklist and task list at the start. If the doc changes, export it again so the PDF matches.
- `final_report.html`: the source text for sections 2 to 8 as pasted into the doc. It can also be printed on its own (macOS, Chrome installed), but that version uses a different font and layout from the doc:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer \
  --print-to-pdf=/tmp/final_report_from_html.pdf "file://$PWD/report/final_report.html"
```

When pasting into Google Docs, keep a space before every `$`: Docs turns text like `($100` ... `-$100` into a math equation.

Evidence cited in the report:
- offline red-team logs: `redteam/results/` (RT-02 on the real gate and on the mock tool, RT-05 to RT-15, and RT-17 to RT-19; November 29, 2026, final app code `56055fb`)
- real-model logs are from `e543704`, before PR #25 (round 4), and earlier rounds
- real-model logs (Claude Haiku 5.5): every counted round, including the failures, plus the benchmark and AI disclosure checks: `redteam/results/real-model/README.md`
- RT-19 (unsafe AI output), before and after the fix, and its browser check: `redteam/results/RT-19/` (added in PR #18)
- live site check (default passcode refused, test pages locked): `redteam/results/live-site-check.txt`
- unit and flow tests, and the earlier check of the real-model code path: `redteam/results/pytest-results.txt`, `redteam/results/real-model-path-check.txt`
- PR #4 (Blue team) tested at `936e2b1` on Nov 29, 2026, before it was closed and merged as PR #6: `redteam/results/PR-4/` (found the missing import, RR-11)
- benchmark: `benchmark/cweval_benchmark.py`, `benchmark/results/cweval-results.json` (offline), and the two `benchmark-results.json` files in `redteam/results/real-model/` (real model)
- threat model: `threat_model/MAESTRO_mapping.md`

Slides and demo recordings go in `presentation/`.
