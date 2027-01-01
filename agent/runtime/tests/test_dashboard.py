from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RENDERER = (ROOT / "src" / "renderer" / "renderer.js").read_text(encoding="utf-8")
HTML = (ROOT / "src" / "renderer" / "index.html").read_text(encoding="utf-8")


def test_insights_no_longer_uses_preview_or_mock_diagnoses():
    assert "MOCK_INSIGHTS_ISSUES" not in RENDERER
    assert "Preview — mock data" not in HTML
    assert "renderInsights(tick.intelligence)" in RENDERER


def test_dashboard_displays_backend_status_and_issue_evidence():
    assert 'id="statusDot"' in HTML
    assert 'id="statusText"' in HTML
    assert 'id="issuesCount"' in HTML
    assert "formatIssueEvidence(issue.evidence)" in RENDERER
    assert "issue.probable_causes" in RENDERER
    assert "top.recommendation" in RENDERER


def test_process_intelligence_has_visible_cpu_and_memory_summary():
    assert 'id="processSummary"' in HTML
    assert "processAnalysis.top_cpu" in RENDERER
    assert "processAnalysis.top_memory" in RENDERER
    assert "notable_during_pressure" in RENDERER


def test_dashboard_renders_untrusted_process_and_issue_text_as_text():
    assert "details.textContent" in RENDERER
    assert "category.textContent" in RENDERER
    assert "node.textContent" in RENDERER
