# Final report

- `Final_Report.pdf`: the final report, exported unchanged from the **Final Report** tab of the team Google Doc (File > Download > PDF); page 1 is the team's deliverables checklist. If the doc changes, export it again so the PDF matches.
- `final_report.html`: the source text for sections 2 to 8 as pasted into the doc. It can also be printed on its own (macOS, Chrome installed), but that version uses a different font and layout from the doc:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer \
  --print-to-pdf=/tmp/final_report_from_html.pdf "file://$PWD/report/final_report.html"
```

When pasting into Google Docs, keep a space before every `$`: Docs turns text like `($100` ... `-$100` into a math equation.

Evidence cited in the report:
- red-team logs: `redteam/results/` (re-run Nov 29, 2026 on `main` at `73d75a5`, which includes the Blue team's PR #6; no API key, so RT-02 is mock-tool only and RT-05 to RT-08 use the offline stand-in)
- Blue-team tests and the real-model code path check on `main`: `redteam/results/pytest-results.txt`, `redteam/results/real-model-path-check.txt`
- PR #4 (Blue team) tested at `936e2b1` on Nov 29, 2026, before it was closed and merged as PR #6: `redteam/results/PR-4/` (found the missing import, RR-11)
- benchmark: `benchmark/cweval_benchmark.py` and `benchmark/results/cweval-results.json`
- threat model: `threat_model/MAESTRO_mapping.md`

Slides and demo recordings go in `presentation/`.
