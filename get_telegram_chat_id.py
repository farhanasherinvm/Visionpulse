"""Print chat IDs from recent messages sent to the configured Telegram bot."""
import os
import sys

import requests


def main() -> int:
    token = os.getenv("VISIONPULSE_TELEGRAM_BOT_TOKEN")
    if not token:
        print('Token is missing. In Command Prompt, first run:')
        print('set "VISIONPULSE_TELEGRAM_BOT_TOKEN=YOUR_NEW_BOT_TOKEN"')
        return 1

    api_url = f"https://api.telegram.org/bot{token}"
    try:
        identity_response = requests.get(f"{api_url}/getMe", timeout=10)
        identity = identity_response.json()
    except (requests.RequestException, ValueError):
        # Avoid printing request exceptions because the request URL contains the token.
        print("Could not reach Telegram. Check your internet connection and try again.")
        return 1

    if not identity_response.ok or not identity.get("ok"):
        print("Telegram rejected the token. Check that the new BotFather token is correct.")
        return 1
    bot_username = identity.get("result", {}).get("username", "unknown bot")
    print(f"Connected to @{bot_username}.")

    try:
        response = requests.get(f"{api_url}/getUpdates", timeout=10)
        result = response.json()
    except (requests.RequestException, ValueError):
        print("Could not retrieve bot messages from Telegram. Please retry.")
        return 1

    if not response.ok or not result.get("ok"):
        print("Telegram could not return updates for this bot. Please retry.")
        return 1

    chats = {}
    for update in result.get("result", []):
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat")
        if chat and "id" in chat:
            chats[chat["id"]] = chat.get("type", "unknown")

    if not chats:
        print(f"No messages found for @{bot_username}. Open that exact bot, send /start, then run this again.")
        return 1

    print("Chat ID(s):")
    for chat_id, chat_type in chats.items():
        print(f"  {chat_id} ({chat_type})")
    print('Set the ID in Command Prompt with: set "VISIONPULSE_TELEGRAM_CHAT_ID=CHAT_ID"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
