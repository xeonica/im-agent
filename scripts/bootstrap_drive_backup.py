"""One-time LOCAL Google OAuth bootstrap for IM Agent's private Drive backup.

Run on the owner's computer using a Google Cloud Desktop OAuth client JSON.
Does not deploy a callback route or change any Vercel settings. No credential is
printed. The new output JSON is created exclusively with owner-only permissions.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

SCOPE = "https://www.googleapis.com/auth/drive.file"


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def save_secret_file(path: Path, values: dict):
    # No overwrite (or symlink following), no mode permitting another local user.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        json.dump(values, out, indent=2, ensure_ascii=False)


def authorize(client: dict, account_hint: str | None) -> dict:
    verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(32)
    outcome: dict[str, str] = {}

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            # Standard HTTP request logging would expose the authorization code.
            pass

        def do_GET(self):
            parsed = urlparse(self.path)
            q = parse_qs(parsed.query)
            if parsed.path != "/" or q.get("state") != [state]:
                self.send_error(400, "Invalid OAuth callback")
                return
            if q.get("code"):
                outcome["code"] = q["code"][0]
            else:
                outcome["error"] = "Google authorization denied or incomplete"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b"OAuth response received. You can close this tab.")

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        server.timeout = 1
        redirect = f"http://127.0.0.1:{server.server_port}/"
        query = {"client_id": client["client_id"], "redirect_uri": redirect,
                 "response_type": "code", "scope": SCOPE, "access_type": "offline",
                 "prompt": "consent", "state": state, "code_challenge": pkce_challenge(verifier),
                 "code_challenge_method": "S256"}
        if account_hint:
            query["login_hint"] = account_hint
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(query)
        if not webbrowser.open(url):
            raise RuntimeError("Could not open the local browser. Run on the owner's desktop.")
        deadline = time.monotonic() + 180
        while not outcome and time.monotonic() < deadline:
            server.handle_request()
        if not outcome.get("code"):
            raise RuntimeError(outcome.get("error", "OAuth timed out"))
    token = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": client["client_id"], "client_secret": client["client_secret"],
        "code": outcome["code"], "code_verifier": verifier, "redirect_uri": redirect,
        "grant_type": "authorization_code",
    }, timeout=(5, 25), allow_redirects=False)
    if not 200 <= token.status_code < 300:
        raise RuntimeError(f"OAuth token exchange failed (HTTP {token.status_code})")
    values = token.json()
    if not values.get("refresh_token") or not values.get("access_token"):
        raise RuntimeError("Offline refresh token was not granted")
    return values


def create_private_folder(access_token: str, name: str) -> str:
    folder = requests.post("https://www.googleapis.com/drive/v3/files",
        params={"fields": "id,name,shared,capabilities(canAddChildren)"},
        headers={"Authorization": f"Bearer {access_token}"},
        json={"mimeType": "application/vnd.google-apps.folder", "name": name},
        timeout=(5, 25), allow_redirects=False)
    if not 200 <= folder.status_code < 300:
        raise RuntimeError(f"Drive folder creation failed (HTTP {folder.status_code})")
    meta = folder.json()
    if (not meta.get("id") or meta.get("name") != name or meta.get("shared") is not False
        or not meta.get("capabilities", {}).get("canAddChildren")):
        raise RuntimeError("Could not verify a private, writable folder")
    return meta["id"]


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--client-json", required=True, type=Path, help="Downloaded Desktop OAuth client JSON")
    cli.add_argument("--output", required=True, type=Path, help="New local secret JSON, OUTSIDE the Git checkout")
    cli.add_argument("--account", help="Optional Google login hint; still verify the account during consent")
    cli.add_argument("--folder-name", default="IM Agent Backup")
    args = cli.parse_args()
    try:
        # Refuse if the output is inside the source repository, even if gitignored.
        repo = Path(__file__).resolve().parent.parent
        if args.output.resolve().is_relative_to(repo) or args.output.exists() or not args.output.parent.is_dir():
            raise RuntimeError("Secret output must be a new path outside the source checkout with an existing parent")
        client = json.loads(args.client_json.read_text(encoding="utf-8")).get("installed")
        if not client or not client.get("client_id") or not client.get("client_secret"):
            raise RuntimeError("Use a Google Cloud Desktop OAuth client JSON, not a web/server secret")
        token = authorize(client, args.account)
        folder_id = create_private_folder(token["access_token"], args.folder_name)
        save_secret_file(args.output, {"GOOGLE_DRIVE_CLIENT_ID": client["client_id"],
            "GOOGLE_DRIVE_CLIENT_SECRET": client["client_secret"],
            "GOOGLE_DRIVE_REFRESH_TOKEN": token["refresh_token"],
            "GOOGLE_DRIVE_FOLDER_ID": folder_id})
        print(f"Private backup folder ID: {folder_id}")
        print("Credentials saved to the specified local file. Import these values as Vercel Secret environment variables and remove the temporary local copy securely.")
        print("Nothing has been sent to Vercel. Do not print, commit, or paste the secret JSON into chat.")
        return 0
    except RuntimeError as exc:
        # Only intentionally constructed messages are safe. No provider response body.
        print(str(exc))
        return 1
    except Exception:
        print("Bootstrap failed. Check local credentials, browser consent, Drive API, and output path; no secret values printed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
