"""The UI review's snapshot (`scripts/ui_review/snapshot.js`) keeps what the live form shows.

The bug (the production read-back of 2026-12-02): a select's choice lives on the live element, not in
the markup, and the snapshot copied inputs and text areas only, so the run's shoe picker drew its
first option, "No shoe", beside the shoe the athlete had chosen.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SNAPSHOT_JS = (ROOT / "scripts" / "ui_review" / "snapshot.js").read_text(encoding="utf-8")


def test_the_snapshot_keeps_each_form_control_s_live_value(chromium):
    page = chromium.new_page()
    try:
        page.set_content(
            "<select id='shoe'><option>No shoe</option><option>Cushion pair</option></select>"
            "<input id='effort'><textarea id='note'></textarea>"
        )
        page.select_option("#shoe", "Cushion pair")
        page.fill("#effort", "4")
        page.fill("#note", "Felt easy")
        html = page.evaluate(SNAPSHOT_JS)
        page.set_content(html)
        assert page.eval_on_selector("#shoe", "s => s.options[s.selectedIndex].text") == "Cushion pair"
        assert page.input_value("#effort") == "4"
        assert page.input_value("#note") == "Felt easy"
    finally:
        page.close()
