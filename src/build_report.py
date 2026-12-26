"""Build the single submission PDF: CFO memo + report + answer table.

    python src/build_report.py

Markdown -> HTML (python-markdown) -> PDF (headless Chrome). If Chrome is not
installed the HTML is still written and can be printed to PDF from a browser.
"""
import shutil
import subprocess
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
REP = ROOT / "reports"
CSS = """
@page { size: A4; margin: 16mm 15mm; }
body { font: 10.5pt/1.45 -apple-system, 'Helvetica Neue', Arial, sans-serif; color: #191919; }
h1 { font-size: 19pt; margin: 0 0 8pt; }
h2 { font-size: 13.5pt; margin: 16pt 0 6pt; border-bottom: 1px solid #c2c2c2; padding-bottom: 3pt; }
h3 { font-size: 11.5pt; margin: 12pt 0 4pt; }
p, li { margin: 4pt 0; }
table { border-collapse: collapse; margin: 6pt 0 10pt; font-size: 9pt; width: 100%; }
th, td { border-bottom: 1px solid #e7e7e7; padding: 3pt 6pt; text-align: left; vertical-align: top; }
th { border-bottom: 1px solid #666; font-weight: 600; }
td[style*="right"], th[style*="right"] { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
img { max-width: 100%; }
pre { background: #f6f6f6; padding: 6pt 8pt; font-size: 7.6pt; line-height: 1.3; white-space: pre-wrap;
      border-radius: 3px; page-break-inside: avoid; }
code { font-family: Menlo, Consolas, monospace; font-size: 0.92em; }
hr { border: 0; border-top: 1px solid #c2c2c2; margin: 12pt 0; }
.page { page-break-after: always; }
.memo { font-size: 9.6pt; line-height: 1.36; }
.memo h1 { font-size: 16pt; } .memo h2 { font-size: 11.5pt; margin: 9pt 0 3pt; } .memo p, .memo li { margin: 3pt 0; }
"""
CHROME = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "chromium", "chromium-browser",
    # Windows: Chrome, then Edge (Edge ships with every Windows 10/11 machine)
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def html(md_text):
    return markdown.markdown(md_text, extensions=["tables", "fenced_code", "sane_lists"])


def main():
    memo = html((REP / "cfo_memo.md").read_text(encoding="utf-8"))
    report = html((REP / "report.md").read_text(encoding="utf-8"))
    answers = html((REP / "answers.md").read_text(encoding="utf-8"))
    doc = (f"<!doctype html><html><head><meta charset='utf-8'><title>Zippto Night Owl</title>"
           f"<style>{CSS}</style></head><body>"
           f"<div class='page memo'>{memo}</div><div class='page'>{report}</div><div>{answers}</div></body></html>")
    out_html = REP / "Zippto_Night_Owl_Report.html"
    out_html.write_text(doc, encoding="utf-8")
    to_pdf(out_html, REP / "Zippto_Night_Owl_Report.pdf")

    # The handover guide, as a PDF next to GUIDE.md
    guide = html((ROOT / "GUIDE.md").read_text(encoding="utf-8"))
    guide_html = REP / "GUIDE.html"
    guide_html.write_text(f"<!doctype html><html><head><meta charset='utf-8'><title>Project guide</title>"
                          f"<style>{CSS} pre {{ font-size: 9pt; }}</style></head><body>{guide}</body></html>",
                          encoding="utf-8")
    to_pdf(guide_html, ROOT / "GUIDE.pdf")


def to_pdf(src_html, pdf):
    chrome = next((c for c in CHROME if Path(c).exists() or shutil.which(c)), None)
    if not chrome:
        print("Chrome not found; wrote", src_html)
        return
    subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf}", src_html.as_uri()], check=True, capture_output=True, timeout=120)
    print("wrote", pdf)


if __name__ == "__main__":
    main()
