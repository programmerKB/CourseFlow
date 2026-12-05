#!/usr/bin/env python3
"""Obtain a Gmail API refresh token (gmail.send scope only) and optionally write it into .env.

Before running (Google Cloud Console, same project for every step):
  1. APIs & Services > Library: enable the Gmail API.
  2. Google Auth Platform > Audience: user type "External", and under "Test users" add the Gmail
     account that will send the mail (otherwise Google answers 403 access_denied).
  3. Google Auth Platform > Clients (or Credentials): create an OAuth client of type
     "Desktop app" and download its JSON file (client_secret_....json).

Easiest run on the VM (writes GMAIL_TRANSPORT=api and the four GMAIL_* values into .env,
keeping a backup; .env is owned by root, hence sudo):
  sudo python3 scripts/gmail-oauth.py --client-secrets ~/client_secret.json \\
      --sender you@gmail.com --write-env .env --manual

Without the JSON file:
  python3 scripts/gmail-oauth.py --client-id 1234-abc.apps.googleusercontent.com --manual
  (the client secret is read from GMAIL_CLIENT_SECRET or prompted, never passed on the command line)

Open the printed URL, sign in as the sender account and allow "Send email on your behalf".
With --manual the browser ends on an http://127.0.0.1:... page that does not load; paste that
whole address back. On a remote VM you can instead use `ssh -L 8765:127.0.0.1:8765 <vm>` with
--port 8765. Keep .env and the JSON file out of Git.
"""
import argparse
import base64
import getpass
import hashlib
import http.server
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
SCOPE = 'https://www.googleapis.com/auth/gmail.send'
# Google OAuth client IDs look like 123456789012-abc123def456.apps.googleusercontent.com
CLIENT_ID = re.compile(r'\d{6,}-[a-z0-9]{8,}\.apps\.googleusercontent\.com')
ADDRESS = re.compile(r'[^@\s<>"]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')
ACCESS_DENIED_HELP = (
    'Google denied access (403 access_denied). The OAuth app is in "Testing" and the account you '
    'signed in with is not a test user. In Google Cloud Console open Google Auth Platform > Audience, '
    'add that Gmail account under "Test users" (or press "Publish app"), wait a minute and run this '
    'script again. Sign in with the same account you pass as --sender.')
TOKEN_ERROR_HELP = {
    'invalid_client': 'The client ID or secret is wrong, or the client was deleted. Download the JSON again.',
    'invalid_grant': 'The authorization code expired or was already used. Run the script again and paste '
                     'the new address right away.',
    'redirect_uri_mismatch': 'The OAuth client is not of type "Desktop app". Create a Desktop app client.',
    'unauthorized_client': 'This client may not use this flow. Create an OAuth client of type "Desktop app".',
}
ENV_KEYS = ('GMAIL_TRANSPORT', 'GMAIL_CLIENT_ID', 'GMAIL_CLIENT_SECRET', 'GMAIL_REFRESH_TOKEN', 'GMAIL_SENDER')


def check_client_id(value):
    """Catch the usual copy mistakes before Google answers 401 invalid_client ("OAuth client was not found")."""
    value = value.strip().strip('"\'<>')
    if CLIENT_ID.fullmatch(value):
        return value
    if value.startswith('GOCSPX-'):
        reason = 'this is the client SECRET (GOCSPX-...). Pass the client ID instead.'
    elif not value.isascii() or 'your' in value.lower() or value.startswith('<'):
        reason = 'this is still the example placeholder. Paste your real client ID.'
    elif not value.endswith('.apps.googleusercontent.com'):
        reason = 'a client ID ends with .apps.googleusercontent.com (copy the whole value).'
    else:
        reason = 'the value is incomplete or has extra characters (expected digits-letters.apps.googleusercontent.com).'
    sys.exit('Invalid --client-id: ' + reason + '\nFind it in Google Cloud Console > APIs & Services > Credentials > '
             'OAuth 2.0 Client IDs (type "Desktop app"), in the same project where the Gmail API is enabled.')


def read_client_secrets(path):
    """Return (client_id, client_secret) from the JSON file Google Cloud Console downloads."""
    try:
        with open(os.path.expanduser(path), encoding='utf-8') as handle:
            data = json.load(handle)
    except FileNotFoundError:
        sys.exit(f'{path} was not found. Download the OAuth client JSON from Google Cloud Console first.')
    except (OSError, ValueError):
        sys.exit(f'{path} is not a readable JSON file.')
    if 'web' in data and 'installed' not in data:
        sys.exit('This JSON belongs to a "Web application" client. Create an OAuth client of type '
                 '"Desktop app" and download its JSON instead.')
    client = data.get('installed') if isinstance(data, dict) else None
    if not isinstance(client, dict) or not client.get('client_id') or not client.get('client_secret'):
        sys.exit('The JSON file has no "installed" client_id and client_secret. Download the Desktop app '
                 'client JSON from Google Cloud Console > Google Auth Platform > Clients.')
    return check_client_id(client['client_id']), client['client_secret'].strip()


def sender_header(value):
    value = (value or '').strip()
    if not value:
        return None
    match = ADDRESS.search(value)
    if not match:
        sys.exit('--sender must contain the Gmail address that grants access, e.g. you@gmail.com.')
    if not match[0].isascii() or re.search(r'your|example|帳號', match[0], re.I):
        sys.exit(f'--sender looks like the example text ({match[0]}). Use the real Gmail address you sign in with.')
    return value if '<' in value else f'CourseFlow <{match[0]}>'


def wait_for_code(port, state):
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (http.server API)
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if query.get('state', [''])[0] != state:
                self.send_error(400, 'State mismatch')
                return
            result['code'] = query.get('code', [''])[0]
            result['error'] = query.get('error', [''])[0]
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.end_headers()
            self.wfile.write('CourseFlow received the authorization. You can close this tab.'.encode())

        def log_message(self, *_args):
            pass

    with http.server.HTTPServer(('127.0.0.1', port), Handler) as server:
        while 'code' not in result:
            server.handle_request()
    if result['error'] == 'access_denied':
        sys.exit(ACCESS_DENIED_HELP)
    if result['error'] or not result['code']:
        sys.exit(f'Authorization was not granted: {result["error"] or "no code"}')
    return result['code']


class PasteAgain(Exception):
    """The pasted text is not the final redirect yet; ask again with the same authorization request."""


def code_from_pasted_address(address, state):
    address = address.strip()
    parts = urllib.parse.urlsplit(address)
    query = urllib.parse.parse_qs(parts.query)
    if query.get('error', [''])[0] == 'access_denied':
        sys.exit(ACCESS_DENIED_HELP)
    if parts.hostname and parts.hostname.endswith('google.com'):
        raise PasteAgain('This is still a Google page. In the browser press "Continue" (繼續) on every screen, '
                         'tick "Send email on your behalf", and copy the address once it starts with http://127.0.0.1')
    if not address:
        raise PasteAgain('Nothing was pasted.')
    if query.get('state', [''])[0] != state or not query.get('code'):
        raise PasteAgain('This address does not contain the authorization code of this request. Paste the whole '
                         'http://127.0.0.1:... address (it ends with ...&code=...&scope=...). Addresses from an '
                         'earlier run do not work.')
    return query['code'][0]


def prompt_for_code(state, attempts=5):
    prompt = 'After allowing access, paste the full http://127.0.0.1:... address shown in the browser: '
    for _ in range(attempts):
        try:
            return code_from_pasted_address(input(prompt), state)
        except PasteAgain as problem:
            print(f'\n{problem}\n')
            prompt = 'Paste the http://127.0.0.1:... address: '
    sys.exit('No valid address was pasted. Run the script again to get a new link.')


def exchange_code(client_id, secret, code, verifier, redirect_uri):
    body = urllib.parse.urlencode({
        'client_id': client_id, 'client_secret': secret, 'code': code, 'code_verifier': verifier,
        'grant_type': 'authorization_code', 'redirect_uri': redirect_uri}).encode()
    request = urllib.request.Request(TOKEN_URL, data=body, method='POST',
                                     headers={'Content-Type': 'application/x-www-form-urlencoded'})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        try:
            reason = json.load(error).get('error', '')
        except (ValueError, AttributeError):
            reason = ''
        sys.exit(f'Token exchange failed (HTTP {error.code} {reason}). '
                 + TOKEN_ERROR_HELP.get(reason, 'Check the client ID, secret and test user.'))
    except urllib.error.URLError:
        sys.exit('Could not reach oauth2.googleapis.com. Check the VM\'s Internet connection.')


def update_env_file(path, values):
    """Set the given keys in an env file (replace or append), keep a timestamped backup and the file mode."""
    path = os.path.abspath(os.path.expanduser(path))
    lines = []
    if os.path.exists(path):
        with open(path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        backup = f'{path}.bak-{time.strftime("%Y%m%d%H%M%S")}'
        shutil.copy2(path, backup)
        print(f'Backup of the previous file: {backup}')
    seen = set()
    for index, line in enumerate(lines):
        key = line.split('=', 1)[0].strip()
        if key in values and not line.lstrip().startswith('#'):
            lines[index] = f'{key}={values[key]}' if key not in seen else ''
            seen.add(key)
    missing = [key for key in values if key not in seen]
    if missing:
        lines += ['', '# Gmail API (written by scripts/gmail-oauth.py)'] + [f'{key}={values[key]}' for key in missing]
    stat = os.stat(path) if os.path.exists(path) else None
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.env.')
    with os.fdopen(handle, 'w', encoding='utf-8') as out:
        out.write('\n'.join(lines).rstrip('\n') + '\n')
    os.chmod(temporary, stat.st_mode & 0o777 if stat else 0o600)
    if stat and hasattr(os, 'chown'):
        try:
            os.chown(temporary, stat.st_uid, stat.st_gid)
        except PermissionError:
            pass
    os.replace(temporary, path)
    print(f'Updated {path}: ' + ', '.join(values))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--client-secrets', metavar='JSON', help='The Desktop app client JSON downloaded from Google.')
    source.add_argument('--client-id', help='The client ID; the secret is then prompted.')
    parser.add_argument('--sender', help='Gmail address that grants access, e.g. you@gmail.com.')
    parser.add_argument('--write-env', metavar='PATH', help='Write the values into this env file (e.g. .env).')
    parser.add_argument('--port', type=int, default=0, help='Loopback port (default: random free port).')
    parser.add_argument('--manual', action='store_true', help='Paste the final browser URL instead of listening.')
    args = parser.parse_args()
    if args.client_secrets:
        client_id, secret = read_client_secrets(args.client_secrets)
    else:
        client_id = check_client_id(args.client_id)
        secret = os.environ.get('GMAIL_CLIENT_SECRET') or getpass.getpass('OAuth client secret: ')
    sender = sender_header(args.sender)
    if args.write_env and not sender:
        sys.exit('--write-env needs --sender (the Gmail address that grants access).')
    if args.write_env:
        # Check before the browser step: an authorization code can be used only once.
        target = os.path.abspath(os.path.expanduser(args.write_env))
        writable = (os.access(target, os.R_OK | os.W_OK) if os.path.exists(target)
                    else os.access(os.path.dirname(target), os.W_OK))
        if not writable:
            sys.exit(f'Cannot read and write {args.write_env}. Run the same command with sudo '
                     '(the project .env belongs to root).')
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    state = secrets.token_urlsafe(24)
    port = args.port
    if not port:
        with http.server.HTTPServer(('127.0.0.1', 0), http.server.BaseHTTPRequestHandler) as probe:
            port = probe.server_address[1]
    redirect_uri = f'http://127.0.0.1:{port}/'
    url = AUTH_URL + '?' + urllib.parse.urlencode({
        'client_id': client_id, 'redirect_uri': redirect_uri, 'response_type': 'code', 'scope': SCOPE,
        'access_type': 'offline', 'prompt': 'consent', 'state': state,
        'code_challenge': challenge, 'code_challenge_method': 'S256'})
    print('Open this URL in a browser and sign in with the sender Gmail account'
          + (f' ({sender})' if sender else '') + ':\n\n' + url + '\n')
    print('If Google warns that the app is not verified, choose "Continue" (it is your own test app).\n')
    if args.manual:
        code = prompt_for_code(state)
    else:
        print(f'Waiting for the browser redirect on {redirect_uri} ...')
        code = wait_for_code(port, state)
    tokens = exchange_code(client_id, secret, code, verifier, redirect_uri)
    if 'refresh_token' not in tokens:
        sys.exit('Google returned no refresh token. Remove the app at myaccount.google.com/permissions and retry.')
    if SCOPE not in tokens.get('scope', '').split():
        sys.exit('The "Send email on your behalf" permission was not granted. Run again and tick it.')
    values = {'GMAIL_TRANSPORT': 'api', 'GMAIL_CLIENT_ID': client_id, 'GMAIL_CLIENT_SECRET': secret,
              'GMAIL_REFRESH_TOKEN': tokens['refresh_token']}
    if sender:
        values['GMAIL_SENDER'] = sender
    if args.write_env:
        update_env_file(args.write_env, values)
        print('\nNext: sudo ./deploy.sh --skip-seed, then '
              'sudo docker compose exec api python -m app.cli.manage verify-email --send-to <your inbox>')
        return
    print('\nAdd these lines to .env (do not commit them):\n')
    for key in ENV_KEYS:
        print(f'{key}={values.get(key, "CourseFlow <the-sender-account@gmail.com>")}')


if __name__ == '__main__':
    main()
