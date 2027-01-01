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



def test_groq_chat_panel_is_on_demand_and_uses_local_api_only():
    assert 'id="aiChatToggle"' in HTML
    assert 'id="aiChatForm"' in HTML
    assert 'id="aiChatInput"' in HTML
    assert 'id="aiChatSend"' in HTML
    assert 'const AI_API_BASE_URL = "http://127.0.0.1:8765"' in RENDERER
    assert 'AI_API_BASE_URL + "/api/ai/status"' in RENDERER
    assert 'AI_API_BASE_URL + "/api/ai/chat"' in RENDERER
    assert "refreshAIStatus();" in RENDERER
    assert "appendAIMessage" in RENDERER


def test_ai_response_is_rendered_as_text_not_html():
    assert "body.textContent = String(content || \"\")" in RENDERER
    assert "body.innerHTML" not in RENDERER


def test_ai_answers_use_safe_markdown_renderer_for_tables_lists_and_code():
    assert "renderSafeMarkdown(body" in RENDERER
    assert "createElement(\"table\")" in RENDERER
    assert 'document.createElement(ordered ? "ol" : "ul")' in RENDERER
    assert "body.innerHTML" not in RENDERER


def test_phase6_approval_ui_requires_explicit_confirmation_and_local_header():
    assert 'id="optimizationSection"' in HTML
    assert 'id="optimizationCandidates"' in HTML
    assert "X-Visyst-Local-Action" in RENDERER
    assert "window.confirm(" in RENDERER
    assert '"/approve"' in RENDERER
    assert '"/cancel"' in RENDERER
    assert '"/restore"' in RENDERER


def test_cooling_panel_does_not_offer_unverified_fan_controls():
    assert 'id="tabFan">Cooling' in HTML
    assert 'id="coolingCpuTemp"' in HTML
    assert 'id="coolingFanSensor"' in HTML
    assert 'id="modeManual"' not in HTML
    assert "zone-slider" not in HTML
    assert "supported fan-speed control interface" in HTML
    assert "embedded-controller or firmware registers" in HTML


def test_ai_chat_normalizes_structured_errors_and_trims_history():
    assert "formatAIErrorDetail" in RENDERER
    assert "Array.isArray(detail)" in RENDERER
    assert "item.msg" in RENDERER
    assert "prepareAIHistory(aiConversation)" in RENDERER
    assert "item.content.trim().slice(0, 1600)" in RENDERER
    assert "response.text()" in RENDERER
    assert "String(payload.answer)" not in RENDERER


def test_cooling_panel_renders_only_detected_fan_rpm_sensors():
    assert 'id="coolingFanReadings"' in HTML
    assert 'id="coolingFanSensor"' in HTML
    assert "tick?.fans" in RENDERER
    assert "Not reported" in RENDERER
    assert "Math.round(Number(fan.rpm))" in RENDERER



def test_protected_windows_processes_are_not_offered_process_actions():
    assert '"memcompression"' in RENDERER
    assert '"wmiprvse.exe"' in RENDERER
    assert "Protected Windows process — no actions" in RENDERER
