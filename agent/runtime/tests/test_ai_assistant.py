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
