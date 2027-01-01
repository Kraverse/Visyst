import asyncio
import json
import httpx
import pytest
from ai_assistant import GroqAIError, GroqAssistant


def test_missing_key_fails_closed_without_network_call():
    assistant = GroqAssistant(api_key="")
    assert assistant.is_configured is False
    with pytest.raises(GroqAIError) as error:
        asyncio.run(assistant.chat("How is my PC?", [], {}))
    assert error.value.status_code == 503
    assert "GROQ_API_KEY" in error.value.message


def test_tool_call_uses_only_allowlisted_read_only_telemetry():
    requests = []
    def handler(request):
        payload = json.loads(request.content.decode("utf-8"))
        requests.append(payload)
        if len(requests) == 1:
            return httpx.Response(200, json={"choices":[{"message":{
                "role":"assistant","content":None,"tool_calls":[{
                    "id":"call_processes","type":"function","function":{
                        "name":"get_top_processes",
                        "arguments":"{\"sort_by\":\"memory\",\"limit\":2}"}}],
            },"finish_reason":"tool_calls"}]})
        return httpx.Response(200, json={"choices":[{"message":{
            "role":"assistant","content":"Chrome is the largest sampled process by memory."},
            "finish_reason":"stop"}]})
    telemetry = {"timestamp":"2027-01-01T08:00:00+00:00","top_processes":[
        {"pid":10,"name":"chrome.exe","cpu_pct":4.0,"memory_mb":600.0},
        {"pid":11,"name":"python.exe","cpu_pct":20.0,"memory_mb":80.0}]}
    assistant = GroqAssistant(api_key="test-key",transport=httpx.MockTransport(handler))
    result = asyncio.run(assistant.chat("Which app uses most memory?",[],telemetry))
    assert result["answer"].startswith("Chrome")
    assert result["tools_used"] == ["get_top_processes"]
    assert {item["function"]["name"] for item in requests[0]["tools"]} == {
        "get_current_metrics","get_active_issues","get_top_processes"}
    tool_message = next(item for item in requests[1]["messages"] if item["role"]=="tool")
    assert '"name": "chrome.exe"' in tool_message["content"]
    assert '"pid"' not in tool_message["content"]
    assert requests[0]["tool_choice"] == "auto"
    assert "tools" not in requests[1]


def test_unknown_tool_is_never_executed_and_receives_safe_error():
    requests = []
    def handler(request):
        payload = json.loads(request.content.decode("utf-8"))
        requests.append(payload)
        if len(requests) == 1:
            return httpx.Response(200, json={"choices":[{"message":{
                "role":"assistant","content":None,"tool_calls":[{
                    "id":"call_bad","type":"function","function":{
                        "name":"run_shell_command","arguments":"{\"command\":\"whoami\"}"}}]}}]})
        return httpx.Response(200, json={"choices":[{"message":{
            "role":"assistant","content":"I can only inspect telemetry."}}]})
    assistant = GroqAssistant(api_key="test-key",transport=httpx.MockTransport(handler))
    result = asyncio.run(assistant.chat("Run a command",[],{"top_processes":[]}))
    assert result["answer"] == "I can only inspect telemetry."
    tool_message = next(item for item in requests[1]["messages"] if item["role"]=="tool")
    assert "not available" in tool_message["content"]


def test_metrics_tool_explains_fan_controls_are_read_only():
    result = GroqAssistant._run_tool(
        "get_current_metrics",
        {},
        {"fans":[{"name":"CPU Fan","rpm":2200},{"name":"GPU Fan","rpm":None}]},
    )
    assert result["fan_sensors"] == [{"name":"CPU Fan","rpm":2200},{"name":"GPU Fan"}]
    assert result["fan_control"]["available"] is False
    assert "read-only" in result["fan_control"]["reason"]


def test_fan_guidance_does_not_claim_visyst_can_change_speed():
    from ai_assistant import SYSTEM_PROMPT

    assert "cannot currently change" in SYSTEM_PROMPT
    assert "manufacturer-provided" in SYSTEM_PROMPT
    assert "you cannot" in SYSTEM_PROMPT



def test_live_telemetry_is_included_even_when_model_skips_tool_calls():
    captured = []

    def handler(request):
        payload = json.loads(request.content.decode("utf-8"))
        captured.append(payload)
        return httpx.Response(200, json={"choices":[{"message":{
            "role":"assistant",
            "content":"Your live snapshot shows elevated RAM pressure. Start by reviewing Chrome tabs.",
        }}]})

    telemetry = {
        "timestamp": "2027-01-01T09:00:00+00:00",
        "cpu": {"total_usage_pct": 22.0},
        "ram": {"used_pct": 90.1, "used_mb": 7147.0, "total_mb": 7933.0, "available_mb": 786.0},
        "gpu": [],
        "temperatures_c": {},
        "storage": {"partitions": [{"mountpoint":"C:", "used_pct":40.0, "free_gb":280.0, "total_gb":475.0}]},
        "intelligence": {
            "overall_status":"warning",
            "summary":"1 sustained performance issue(s) detected.",
            "active_issue_count":1,
            "issues":[{
                "category":"memory",
                "severity":"warning",
                "title":"System memory pressure is elevated",
                "evidence":{"value":90.1,"unit":"%","observed_duration_seconds":130,
                            "used_mb":7147,"total_mb":7933},
                "recommendation":"Review memory-heavy applications.",
            }],
        },
        "top_processes":[
            {"pid":101,"name":"chrome.exe","cpu_pct":66.0,"memory_mb":577.0},
            {"pid":102,"name":"MemCompression","cpu_pct":1.0,"memory_mb":615.0},
            {"pid":103,"name":"python.exe","cpu_pct":24.0,"memory_mb":79.0},
        ],
    }
    assistant = GroqAssistant(api_key="test-key", transport=httpx.MockTransport(handler))
    result = asyncio.run(assistant.chat("How can I improve my laptop performance?", [], telemetry))

    assert result["answer"].startswith("Your live snapshot")
    assert result["tools_used"] == []
    assert len(captured) == 1
    system_messages = [item["content"] for item in captured[0]["messages"] if item["role"] == "system"]
    assert any("LATEST LIVE VISYST TELEMETRY SNAPSHOT" in item for item in system_messages)
    snapshot_text = next(item for item in system_messages if "LATEST LIVE VISYST TELEMETRY SNAPSHOT" in item)
    assert '"used_pct":90.1' in snapshot_text
    assert '"observed_duration_seconds":130' in snapshot_text
    assert '"name":"chrome.exe"' in snapshot_text
    assert '"name":"MemCompression"' in snapshot_text
    assert '"pid"' not in snapshot_text
    assert captured[0]["max_completion_tokens"] == 700


def test_live_snapshot_handles_non_finite_sensor_values():
    from ai_assistant import _live_snapshot_message

    snapshot = _live_snapshot_message({
        "ram": {"used_pct": float("nan")},
        "top_processes": [],
    })
    assert "NaN" not in snapshot
    assert '"used_pct":null' in snapshot


def test_assistant_must_use_supplied_live_metrics_for_performance_questions():
    from ai_assistant import SYSTEM_PROMPT

    assert "included with EVERY user" in SYSTEM_PROMPT
    assert "Never tell the" in SYSTEM_PROMPT
    assert "exactly three" in SYSTEM_PROMPT
    assert "at most 220 words" in SYSTEM_PROMPT
    assert "MemCompression is a Windows memory-management component" in SYSTEM_PROMPT
    assert "Do not tell users to kill MemCompression" not in SYSTEM_PROMPT


def test_performance_prompt_limits_output_and_avoids_false_paging_claims():
    from ai_assistant import SYSTEM_PROMPT

    assert "at most 220 words" in SYSTEM_PROMPT
    assert "exactly three" in SYSTEM_PROMPT
    assert "Do not use Markdown tables" in SYSTEM_PROMPT
    assert "Never claim paging or swapping unless telemetry directly measures it." in SYSTEM_PROMPT
    assert "supported capacity and upgradeability" in SYSTEM_PROMPT


def test_process_snapshot_aggregates_same_name_processes_and_marks_visyst_pid(monkeypatch):
    import ai_assistant

    monkeypatch.setattr(ai_assistant.os, "getpid", lambda: 99)
    result = GroqAssistant._run_tool("get_top_processes", {"sort_by":"memory","limit":5}, {
        "top_processes":[
            {"pid":10,"name":"chrome.exe","cpu_pct":10.0,"memory_mb":400.0},
            {"pid":11,"name":"chrome.exe","cpu_pct":5.0,"memory_mb":300.0},
            {"pid":99,"name":"python.exe","cpu_pct":21.7,"memory_mb":73.0},
            {"pid":15,"name":"MemCompression","cpu_pct":1.1,"memory_mb":276.0},
        ]
    })
    by_name = {item["name"]: item for item in result["processes"]}
    assert by_name["chrome.exe"]["memory_mb"] == 700.0
    assert by_name["chrome.exe"]["instance_count"] == 2
    assert by_name["chrome.exe"]["is_visyst_runtime"] is False
    assert by_name["python.exe"]["is_visyst_runtime"] is True
    assert "pid" not in by_name["python.exe"]
    assert by_name["MemCompression"]["is_visyst_runtime"] is False
