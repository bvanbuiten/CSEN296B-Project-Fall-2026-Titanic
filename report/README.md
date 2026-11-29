# Final report

- `Final_Report.pdf`: the final report (sections 1 to 9), exported from the **Final Report** tab of the team Google Doc (File > Download > PDF), without page 1 (the team's deliverables checklist). If the doc changes, export it again so the PDF matches.
- `final_report.html`: the source text for sections 2 to 8 as pasted into the doc. It can also be printed on its own (macOS, Chrome installed), but that version uses a different font and layout from the doc:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer \
  --print-to-pdf=/tmp/final_report_from_html.pdf "file://$PWD/report/final_report.html"
```

When pasting into Google Docs, keep a space before every `$`: Docs turns text like `($100` ... `-$100` into a math equation.

Evidence cited in the report:
- red-team logs: `redteam/results/` (re-run Nov 28, 2026 on `main` at `f63bf6d`; no API key, so RT-02 is mock-tool only and RT-05 to RT-08 use the offline stand-in)
- PR #4 (Blue team, open, pending merge) tested Nov 29, 2026: `redteam/results/PR-4/` (new unit and flow tests, red-team re-run, and the real-model import check)
- benchmark: `benchmark/cweval_benchmark.py` and `benchmark/results/cweval-results.json`
- threat model: `threat_model/MAESTRO_mapping.md`

Slides and demo recordings go in `presentation/`.
