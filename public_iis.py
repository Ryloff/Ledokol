import base64
import secrets
from pathlib import Path

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse

from app import app
from database import LOCAL

PASSWORD_FILE = LOCAL / "iis" / "public-password.txt"


def load_password(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="ascii") as handle:
            handle.write(secrets.token_urlsafe(27) + "\n")
    except FileExistsError:
        pass
    password = path.read_text(encoding="ascii").strip()
    if len(password) < 24 or not all(char.isalnum() or char in "_-" for char in password):
        raise RuntimeError("The IIS access password file is invalid.")
    return password


class PasswordGate:
    def __init__(self, app, password):
        self.app = app
        self.token = base64.b64encode(f"bi:{password}".encode("ascii"))

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "private, no-store"
                headers["X-BI-Public"] = "protected"
            await send(message)

        value = Headers(scope=scope).get("authorization", "")
        scheme, _, credentials = value.partition(" ")
        if scheme.lower() != "basic" or not secrets.compare_digest(credentials.encode("utf-8"), self.token):
            response = PlainTextResponse("BI demo: sign in to continue.", status_code=401,
                                         headers={"WWW-Authenticate": 'Basic realm="BI Demo", charset="UTF-8"'})
            await response(scope, receive, private_send)
            return
        await self.app(scope, receive, private_send)


def create_public_app():
    return PasswordGate(app, load_password(PASSWORD_FILE))
