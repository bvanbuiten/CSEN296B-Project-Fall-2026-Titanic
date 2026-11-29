# Final report

- `Final_Report.pdf`: the final report (sections 1 to 9).
- `final_report.html`: its source. Rebuild the PDF from the repo root (macOS, Chrome installed):

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer \
  --print-to-pdf=report/Final_Report.pdf "file://$PWD/report/final_report.html"
```

Evidence cited in the report:
- red-team logs: `redteam/results/` (re-run Nov 28, 2026 on `main` at `f63bf6d`; no API key, so RT-02 is mock-tool only and RT-05 to RT-08 use the offline stand-in)
- benchmark: `benchmark/cweval_benchmark.py` and `benchmark/results/cweval-results.json`
- threat model: `threat_model/MAESTRO_mapping.md`

Slides and demo recordings go in `presentation/`.
