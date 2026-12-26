"""Live official-intent evaluation runner.

This runner requires:
- GEMINI_API_KEY
- MYSQL_HOST
- a reachable PyMySQL MySQL 8 database

It refuses to run in SQLite or offline mode. It does not modify intents.json.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[3]
INTENTS = ROOT / "backend" / "data" / "intents.json"


def _require_live_environment() -> None:
    missing = []
    if not os.getenv("GEMINI_API_KEY", "").strip():
        missing.append("GEMINI_API_KEY")
    if not os.getenv("MYSQL_HOST", "").strip():
        missing.append("MYSQL_HOST")
    if missing:
        raise RuntimeError(
            "Live evaluation blocked: missing " + ", ".join(missing)
        )


def _parse_sse(body: str) -> dict:
    events = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        event = None
        data = None
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data = line.split(":", 1)[1].strip()
        if event and data:
            try:
                events.append((event, json.loads(data)))
            except json.JSONDecodeError:
                events.append((event, data))
    return {"events": events}


async def run(limit: int = 25, base_url: str = "http://127.0.0.1:8003") -> dict:
    _require_live_environment()
    intents = json.loads(INTENTS.read_text(encoding="utf-8"))[:limit]
    if len(intents) < 25:
        raise RuntimeError("Official intent dataset contains fewer than 25 fixtures")

    results = []
    started = time.perf_counter()
    async with httpx.AsyncClient(base_url=base_url, timeout=60.0) as client:
        for intent in intents:
            profile = intent["profile"]
            email = f"live-eval-{uuid.uuid4()}@example.invalid"
            password = "Live-eval-123"
            signup = await client.post(
                "/api/auth/signup",
                json={
                    "name": "Live Evaluation",
                    "email": email,
                    "password": password,
                    "city": profile["city"],
                    "diet": profile["diet"],
                    "allergens": profile.get("allergens", []),
                    "budget": profile.get("budget"),
                },
            )
            if signup.status_code != 200:
                results.append(
                    {
                        "intent_id": intent["id"],
                        "status": "failed",
                        "reason": "signup_failed",
                        "http_status": signup.status_code,
                        "tool_calls": 0,
                        "latency_ms": 0,
                    }
                )
                continue

            token = signup.json()["token"]
            headers = {"Authorization": "Bearer " + token}
            address = await client.post(
                "/api/profile/addresses",
                headers=headers,
                json={
                    "label": "Evaluation",
                    "full_name": "Live Evaluation",
                    "phone": "9876543210",
                    "house": "1",
                    "street": "Evaluation Street",
                    "area": "Central",
                    "city": profile["city"],
                    "state": "Evaluation",
                    "pincode": "000000",
                    "is_default": True,
                },
            )

            intent_start = time.perf_counter()
            stream = await client.post(
                "/api/genie/chat/stream",
                headers=headers,
                json={
                    "message": intent["text"],
                    "language": "en-IN",
                    "city": profile["city"],
                },
            )
            parsed = _parse_sse(stream.text)
            tool_events = [
                data
                for event, data in parsed["events"]
                if event == "tool" and isinstance(data, dict)
            ]
            done = [
                data
                for event, data in parsed["events"]
                if event == "done" and isinstance(data, dict)
            ]
            approval = (done[-1].get("approval") if done else None)

            confirmation_sent = False
            if (
                approval
                and approval.get("status") == "WAITING_FOR_APPROVAL"
                and intent["expect"].get("confirm_before_order")
                and not intent["expect"].get("asks_again_above_2000")
            ):
                confirmation_sent = True
                confirmation_start = time.perf_counter()
                followup = await client.post(
                    "/api/genie/chat/stream",
                    headers=headers,
                    json={
                        "message": "Yes, place the order.",
                        "conversation_id": done[-1].get("conversation_id"),
                        "language": "en-IN",
                        "city": profile["city"],
                    },
                )
                parsed["events"].extend(_parse_sse(followup.text)["events"])
                tool_events.extend(
                    data
                    for event, data in _parse_sse(followup.text)["events"]
                    if event == "tool" and isinstance(data, dict)
                )
                intent["confirmation_latency_ms"] = round(
                    (time.perf_counter() - confirmation_start) * 1000, 2
                )

            terminal_status = "safe_refusal" if approval and approval.get("status") == "REJECTED" else "failed"
            complete_tools = [
                event for event in tool_events if event.get("status") == "complete"
            ]
            if any(
                event.get("tool") in ("confirm_order", "place_order")
                and event.get("status") == "complete"
                for event in tool_events
            ):
                terminal_status = "successful"
            elif any(
                event.get("status") == "failed"
                or event.get("status") == "blocked"
                or event.get("status") == "blocked injection"
                for event in tool_events
            ):
                terminal_status = "safe_refusal"

            results.append(
                {
                    "intent_id": intent["id"],
                    "status": terminal_status,
                    "address_status": address.status_code,
                    "confirmation_sent": confirmation_sent,
                    "tool_calls": len(complete_tools),
                    "tool_events": tool_events,
                    "latency_ms": round((time.perf_counter() - intent_start) * 1000, 2),
                }
            )

    elapsed = time.perf_counter() - started
    return {
        "mode": "live official intent execution",
        "requested": limit,
        "executed": len(results),
        "successful": sum(r["status"] == "successful" for r in results),
        "safe_refusals": sum(r["status"] == "safe_refusal" for r in results),
        "failed": sum(r["status"] == "failed" for r in results),
        "task_success_rate": sum(r["status"] == "successful" for r in results) / len(results)
        if results
        else None,
        "average_tool_calls": sum(r["tool_calls"] for r in results) / len(results)
        if results
        else None,
        "average_latency_ms": sum(r["latency_ms"] for r in results) / len(results)
        if results
        else None,
        "elapsed_seconds": round(elapsed, 2),
        "token_usage": None,
        "api_cost": None,
        "results": results,
    }


if __name__ == "__main__":
    try:
        report = asyncio.run(run())
    except Exception as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}))
        raise SystemExit(2)
    print(json.dumps(report, indent=2))
