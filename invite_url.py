"""Print a least-privilege Discord invite URL for the queue bot."""

import sys
from urllib.parse import urlencode

# View Channel, Send Messages, Embed Links, Read Message History,
# and Use Application Commands.
PERMISSIONS = 1024 + 2048 + 16384 + 65536 + 2147483648


def invite_url(application_id: str) -> str:
    params = urlencode(
        {
            "client_id": application_id,
            "permissions": PERMISSIONS,
            "scope": "bot applications.commands",
        }
    )
    return f"https://discord.com/oauth2/authorize?{params}"


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        raise SystemExit("Usage: python3 invite_url.py <discord_application_id>")
    print(invite_url(sys.argv[1]))
