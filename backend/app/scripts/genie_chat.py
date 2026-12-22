"""Chat with Genie from the terminal against a running API.

Usage (from backend/): python -m app.scripts.genie_chat [--url http://127.0.0.1:8000]
It creates a throwaway evaluation user and shows which provider answered each message.
"""

import argparse

import httpx


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--diet", default="veg")
    parser.add_argument("--city", default="Bengaluru")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=300) as http:
        profile = {"diet": args.diet, "allergens": [], "city": args.city}
        token = http.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
        http.headers["Authorization"] = f"Bearer {token}"
        conversation = None
        print("Type a message; empty line to quit.")
        while message := input("you> ").strip():
            body = {"message": message, "conversation_id": conversation}
            response = http.post("/api/genie/chat", json=body)
            if response.status_code != 200:
                print(f"HTTP {response.status_code}: {response.text}")
                continue
            data = response.json()
            conversation = data["conversation_id"]
            tools = ", ".join(
                f"{c['name']}{'' if c['ok'] else ' ✗ ' + str(c['error_code'])}"
                for c in data["tool_calls"]
            )
            print(f"[{data['provider']} / {data['model']}] tools: {tools or 'none'}")
            print(data["reply"])


if __name__ == "__main__":
    main()
