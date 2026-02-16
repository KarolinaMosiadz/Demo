#!/usr/bin/env python3
"""
Multilingual Campaign Generator

Reads a campaign brief from a text file, generates localized email content
in German, Swedish, and Finnish using the Claude API, then creates a draft
campaign in Customer.io and saves all results to a JSON file.

Usage:
    python campaign_generator.py campaign_brief.txt
    python campaign_generator.py campaign_brief.txt --output results.json
    python campaign_generator.py campaign_brief.txt --dry-run  # skip Customer.io
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import anthropic
import requests
from dotenv import load_dotenv

load_dotenv()

LANGUAGES = {
    "de": "German",
    "sv": "Swedish",
    "fi": "Finnish",
}

CLAUDE_MODEL = "claude-sonnet-4-20250514"


def read_brief(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def generate_content(client: anthropic.Anthropic, brief: str, lang_code: str, lang_name: str) -> dict:
    """Call Claude to generate email subject + body in the target language."""
    prompt = (
        f"You are an expert multilingual marketing copywriter.\n\n"
        f"Below is a campaign brief. Generate an email subject line and email body "
        f"in {lang_name} ({lang_code}) that faithfully follows the brief.\n\n"
        f"Rules:\n"
        f"- Subject line: max 60 characters\n"
        f"- Body: 150-250 words, HTML formatted for email\n"
        f"- Preserve the brand name 'CloudSync Pro' without translating it\n"
        f"- Include the CTA and discount offer prominently\n\n"
        f"Return ONLY valid JSON with two keys: \"subject\" and \"body\".\n\n"
        f"--- BRIEF ---\n{brief}\n--- END BRIEF ---"
    )

    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )

    raw = response.content[0].text
    # Strip markdown code fences if Claude wraps the output
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1]
    if cleaned.endswith("```"):
        cleaned = cleaned.rsplit("```", 1)[0]
    cleaned = cleaned.strip()

    return json.loads(cleaned)


def create_customerio_campaign(api_key: str, contents: dict) -> dict:
    """Create a draft campaign in Customer.io using the App API."""
    # Build the campaign via the Customer.io App API v1
    url = "https://api.customer.io/v1/campaigns"

    # Use the German version as the default content
    default = contents["de"]

    payload = {
        "name": f"Multilingual Campaign - {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}",
        "type": "email",
        "body": default["body"],
        "subject": default["subject"],
        "from_address": "campaigns@example.com",
        "reply_to": "support@example.com",
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    resp = requests.post(url, json=payload, headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.json()


def main():
    parser = argparse.ArgumentParser(description="Generate multilingual campaign content from a brief.")
    parser.add_argument("brief", help="Path to the campaign brief text file")
    parser.add_argument("--output", "-o", default="campaign_output.json", help="Output JSON file (default: campaign_output.json)")
    parser.add_argument("--dry-run", action="store_true", help="Skip Customer.io API call")
    args = parser.parse_args()

    # --- Validate environment ---
    anthropic_key = os.getenv("ANTHROPIC_API_KEY")
    if not anthropic_key:
        sys.exit("Error: ANTHROPIC_API_KEY not set. Copy .env.example to .env and fill in your key.")

    cio_key = os.getenv("CUSTOMERIO_APP_API_KEY")
    if not args.dry_run and not cio_key:
        sys.exit("Error: CUSTOMERIO_APP_API_KEY not set. Copy .env.example to .env and fill in your key.")

    # --- Read brief ---
    print(f"Reading brief from: {args.brief}")
    brief = read_brief(args.brief)
    print(f"Brief loaded ({len(brief)} chars).\n")

    # --- Generate content ---
    client = anthropic.Anthropic(api_key=anthropic_key)
    contents = {}

    for code, name in LANGUAGES.items():
        print(f"Generating {name} ({code}) content...")
        try:
            contents[code] = generate_content(client, brief, code, name)
            print(f"  Subject: {contents[code]['subject']}")
        except (json.JSONDecodeError, KeyError) as e:
            sys.exit(f"Error parsing Claude response for {name}: {e}")
        except anthropic.APIError as e:
            sys.exit(f"Anthropic API error for {name}: {e}")

    print()

    # --- Customer.io draft ---
    cio_result = None
    if args.dry_run:
        print("Dry-run mode: skipping Customer.io campaign creation.")
    else:
        print("Creating draft campaign in Customer.io...")
        try:
            cio_result = create_customerio_campaign(cio_key, contents)
            print(f"  Campaign created: {cio_result}")
        except requests.HTTPError as e:
            print(f"  Warning: Customer.io API error: {e}")
            print(f"  Response: {e.response.text if e.response else 'N/A'}")
            cio_result = {"error": str(e)}

    # --- Save results ---
    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "brief_file": args.brief,
        "content": contents,
        "customerio_response": cio_result,
    }

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f"\nResults saved to: {args.output}")


if __name__ == "__main__":
    main()
