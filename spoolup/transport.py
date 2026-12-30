"""Private OpenSSH forward and a cookie session for the pinned OctoPrint server."""

import contextlib
import hashlib
import http.client
import json
import os
import socket
import subprocess
import tempfile
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import quote

from . import access, pairing


class Intervention(Exception):
    """Only fixed application messages may cross the JSON boundary."""


@contextlib.contextmanager
def tunnel(host, *, askpass=None, browser=False):
    try:
        profile = access.checked_profile(host)
    except (ValueError, OSError):
        raise Intervention("missing_profile", "Use the installation Mac and the original Pi hostname.")
    try:
        pinned = pairing.options(host, allow_pairing=bool(askpass))
    except pairing.PairingError:
        if not askpass:
            raise Intervention("pair_pi", "Run onboard to check the new Pi against the prepared card.")
        raise Intervention("pairing_failed", "Could not match this Pi to the prepared card. "
                           "Check the hostname and existing trust records. Do not accept an unknown key.")
    if pinned:
        askpass = None
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        endpoint = str(Path(temp) / "api")
        if browser:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                endpoint = "127.0.0.1:%d" % probe.getsockname()[1]
        env = dict(os.environ, LC_ALL="C")
        if askpass:
            env.update(SSH_ASKPASS=str(askpass), SSH_ASKPASS_REQUIRE="force", DISPLAY="local")
        command = [
            "/usr/bin/ssh", "-F", str(profile), *pinned, "-N", "-T",
            "-o", "ExitOnForwardFailure=yes", "-o", "UpdateHostKeys=no",
            "-o", "ConnectTimeout=8", "-o", "IdentityAgent=none",
            "-o", "StrictHostKeyChecking=" + ("ask" if askpass else "yes"),
            "-o", "BatchMode=" + ("no" if askpass else "yes"),
            "-L", endpoint + ":127.0.0.1:5000", host,
        ]
        with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as ssh:
            try:
                for _ in range(300):
                    if ssh.poll() is not None:
                        break
                    if browser:
                        try:
                            with socket.create_connection(("127.0.0.1", int(endpoint.split(":")[1])), 1):
                                break
                        except OSError:
                            pass
                    elif os.path.exists(endpoint):
                        break
                    time.sleep(0.2)
                else:
                    raise Intervention("ssh_timeout", "Check the Mac for a verification prompt and retry.")
                if ssh.poll() is not None:
                    # Never return OpenSSH output. It contains device and local account details.
                    errors = ssh.stderr.read()
                    if b"REMOTE HOST IDENTIFICATION HAS CHANGED" in errors:
                        raise Intervention("host_key_changed", "Stop. The SSH identity differs from the saved "
                                           "one. Verify the Pi independently before updating trust. "
                                           "Do not remove keys, retry onboarding or reflash automatically.")
                    if b"Permission denied" in errors:
                        raise Intervention("check_ssh_identity", "Verify the installation Mac and managed SSH key.")
                    if b"Host key verification failed" not in errors:
                        raise Intervention("check_connection", "Check Pi power, network and hostname, then inspect again.")
                    raise Intervention("verify_ssh", "Check power and SSH trust. Run onboard for local "
                                       "fingerprint review. Stop on changed keys. Never reflash.")
                yield (endpoint, ssh) if browser else endpoint
            finally:
                if ssh.poll() is None:
                    ssh.terminate()
                    try:
                        ssh.wait(3)
                    except subprocess.TimeoutExpired:
                        ssh.kill()


class LocalConnection(http.client.HTTPConnection):
    def __init__(self, endpoint):
        super().__init__("127.0.0.1", 5000, timeout=35)
        self.endpoint = endpoint

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.endpoint)


class ResponseError(Intervention):
    def __init__(self, status):
        self.status = status
        super().__init__("check_octoprint", f"OctoPrint returned HTTP {status}. "
                         "Inspect before resuming. Never repeat account creation manually.")


MAX_SNAPSHOT = 8_000_000


class Session:
    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.cookies = SimpleCookie()
        self.http_failed = False

    @contextlib.contextmanager
    def _connection(self):
        # Job dispatch can absorb the exception to report an uncertain write.
        # A failed HTTP channel alone does not prove the SSH forward died.
        try:
            with contextlib.closing(LocalConnection(self.endpoint)) as conn:
                yield conn
            self.http_failed = False
        except (OSError, http.client.HTTPException):
            self.http_failed = True
            raise

    def request(self, path, payload=None):
        body = None if payload is None else json.dumps(payload)
        return self._exchange(path, body, "application/json", (200, 204))

    def revision(self, path):
        headers = {"Host": "127.0.0.1:5000",
                   "Cookie": "; ".join(f"{c.key}={c.coded_value}" for c in self.cookies.values())}
        with self._connection() as conn:
            conn.request("GET", "/downloads/files/local/" + quote(path), headers=headers)
            response = conn.getresponse()
            if response.status != 200:
                raise ResponseError(response.status)
            digest = hashlib.sha256()
            expected = response.length
            total = 0
            while chunk := response.read(131072):
                total += len(chunk)
                digest.update(chunk)
            if expected is not None and total < expected:
                raise http.client.IncompleteRead(b"", expected - total)
            if not total or total != expected:
                raise Intervention("invalid_download", "Could not verify the slice.")
            return digest.hexdigest()

    def snapshot(self):
        return self._exchange("/downloads/camera/current", None, None, (200,), image=True)

    def _exchange(self, path, body, content_type, success, *, image=False):
        headers = {"Host": "127.0.0.1:5000", "X-OctoPrint-Api-Version": "2.0.0",
                   "Cookie": "; ".join(f"{c.key}={c.coded_value}" for c in self.cookies.values())}
        if body is not None:
            headers["X-CSRF-Token"] = self.cookies["csrf_token_P5000"].value
            headers["Content-Type"] = content_type
        with self._connection() as conn:
            conn.request("GET" if body is None else "POST", path, body, headers)
            response = conn.getresponse()
            if path == "/" and response.status == 302 and response.getheader("Location", "").startswith("/login/?"):
                raise Intervention("login_required", "OctoPrint requires an existing login. Use spoolup open.")
            if path == "/api/setup/wizard" and body is None and response.status == 403:
                raise Intervention("login_required", "An administrator login is required.")
            if response.status not in success:
                raise ResponseError(response.status)
            for key, value in response.getheaders():
                if key.lower() == "set-cookie":
                    self.cookies.load(value)
            limit = MAX_SNAPSHOT if image else 4_000_000
            # Bounded HTTPResponse.read(n) can return early on a broken socket
            # without raising IncompleteRead, even with a declared Content-Length.
            expected = response.length
            data = response.read(limit + 1)
            if len(data) > limit or (expected is not None and expected > limit):
                raise Intervention("response_too_large", "Response exceeds the size limit. Check OctoPrint.")
            if expected is not None and len(data) != expected:
                raise http.client.IncompleteRead(b"", expected - len(data))
            if image:
                if response.getheader("Content-Type", "").split(";")[0].lower() != "image/jpeg":
                    raise Intervention("invalid_snapshot", "Expected a JPEG snapshot.")
                return data
            if path in ("/", "/login/"):
                return data.decode()
            return json.loads(data) if data else {}
