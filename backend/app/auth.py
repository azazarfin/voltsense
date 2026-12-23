"""Authentication, Session Signing, Relay Safety Interlock & Control Audit Service.

Security design:
  - Passwords hashed with NIST-standard PBKDF2-HMAC-SHA256 (200,000 iterations +
    128-bit cryptographic salt) and verified via constant-time `hmac.compare_digest`.
  - Stateless HMAC-SHA256 signed bearer tokens (`<payload_b64>.<sig_b64>`) carrying
    `role` (`"admin"` or `"guest"`), expiration `exp`, and `ver` (`token_version`)
    for instant global session revocation on password change or sign-out-everywhere.
  - Strictly keeps password hashes and signing secrets server-side (env + gitignored
    `data/.admin_state.json`); mirrors ONLY non-sensitive operational flags
    (`relay_locked`, `guest_access_enabled`, `audit_log`) to Firebase `/admin_meta`
    so free-tier cloud PaaS restarts preserve safety locks and switch history.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.ml.preprocessing import current_bdt_datetime

PBKDF2_ITERATIONS = 200_000
MAX_AUDIT_ENTRIES = 50
DEFAULT_FALLBACK_PASSWORD = "voltsense2026"

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str, salt_hex: str | None = None) -> str:
    """Create a salted PBKDF2-HMAC-SHA256 password hash string."""
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """Constant-time verification of a password against a PBKDF2-HMAC-SHA256 hash."""
    try:
        algo, iter_str, salt_hex, hash_hex = encoded.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iters = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, TypeError):
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
    return hmac.compare_digest(candidate, expected)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    pad = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + pad).encode("ascii"))


@dataclass(frozen=True)
class AuthPrincipal:
    username: str
    role: str  # "admin" | "guest"
    expires_at: int


class AdminSecurityManager:
    """Thread-safe manager for admin auth, relay safety lock, guest mode & audit log."""

    def __init__(
        self,
        state_path: Path,
        admin_username: str = "admin",
        admin_password: str = DEFAULT_FALLBACK_PASSWORD,
        secret_key: str = "",
        token_ttl_hours: int = 168,
    ) -> None:
        self.state_path = state_path
        self.default_username = admin_username.strip() or "admin"
        self._env_password = admin_password
        self.token_ttl_sec = max(1, int(token_ttl_hours)) * 3600
        self._lock = threading.RLock()

        # Persisted state fields
        self.username: str = self.default_username
        self._password_hash: str = hash_password(admin_password)
        self._password_custom_changed: bool = False
        self._using_default_password: bool = (admin_password == DEFAULT_FALLBACK_PASSWORD)
        self._secret_key: bytes = b""
        self.token_version: int = 1
        self.relay_locked: bool = False
        self.guest_access_enabled: bool = False
        self.audit_log: list[dict[str, Any]] = []

        self._load_or_init(secret_key)

    def _load_or_init(self, configured_secret: str) -> None:
        with self._lock:
            disk: dict[str, Any] = {}
            if self.state_path.exists():
                try:
                    disk = json.loads(self.state_path.read_text(encoding="utf-8"))
                except Exception:
                    disk = {}

            # Signing key: prefer explicit AUTH_SECRET_KEY env, else persisted random 32-byte key
            if configured_secret.strip():
                self._secret_key = hashlib.sha256(configured_secret.strip().encode("utf-8")).digest()
            elif isinstance(disk.get("secret_hex"), str) and len(disk["secret_hex"]) >= 64:
                self._secret_key = bytes.fromhex(disk["secret_hex"])
            else:
                self._secret_key = secrets.token_bytes(32)

            self.username = str(disk.get("username") or self.default_username).strip() or "admin"

            # Respect saved runtime password override if present; otherwise hash env ADMIN_PASSWORD
            if isinstance(disk.get("password_hash"), str) and disk.get("password_custom_changed"):
                self._password_hash = disk["password_hash"]
                self._password_custom_changed = True
                self._using_default_password = verify_password(
                    DEFAULT_FALLBACK_PASSWORD, self._password_hash
                )
            else:
                self._password_hash = hash_password(self._env_password)
                self._password_custom_changed = False
                self._using_default_password = (self._env_password == DEFAULT_FALLBACK_PASSWORD)

            self.token_version = max(1, int(disk.get("token_version", 1) or 1))
            self.relay_locked = bool(disk.get("relay_locked", False))
            self.guest_access_enabled = bool(disk.get("guest_access_enabled", False))
            raw_log = disk.get("audit_log")
            if isinstance(raw_log, list):
                self.audit_log = [e for e in raw_log if isinstance(e, dict)][-MAX_AUDIT_ENTRIES:]

            self._save_local()

    def _save_local(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "username": self.username,
                "password_hash": self._password_hash,
                "password_custom_changed": self._password_custom_changed,
                "secret_hex": self._secret_key.hex(),
                "token_version": self.token_version,
                "relay_locked": self.relay_locked,
                "guest_access_enabled": self.guest_access_enabled,
                "audit_log": self.audit_log[-MAX_AUDIT_ENTRIES:],
            }
            tmp = self.state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.state_path)
        except OSError:
            # Read-only container filesystem fallback: keep state active in memory
            pass

    def hydrate_cloud_meta(self, meta: dict[str, Any] | None) -> None:
        """Restore non-sensitive operational flags & audit history from Firebase on cold boot."""
        if not isinstance(meta, dict):
            return
        with self._lock:
            if "relay_locked" in meta:
                self.relay_locked = bool(meta["relay_locked"])
            if "guest_access_enabled" in meta:
                self.guest_access_enabled = bool(meta["guest_access_enabled"])
            if isinstance(meta.get("audit_log"), list) and not self.audit_log:
                self.audit_log = [e for e in meta["audit_log"] if isinstance(e, dict)][
                    -MAX_AUDIT_ENTRIES:
                ]
            self._save_local()

    def export_cloud_meta(self) -> dict[str, Any]:
        """Return strictly non-sensitive operational state safe to mirror to Firebase."""
        with self._lock:
            return {
                "relay_locked": self.relay_locked,
                "guest_access_enabled": self.guest_access_enabled,
                "audit_log": list(self.audit_log[-MAX_AUDIT_ENTRIES:]),
                "updated_at": current_bdt_datetime().isoformat(),
            }

    @property
    def using_default_password(self) -> bool:
        return self._using_default_password

    def public_auth_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "auth_required": True,
                "guest_access_enabled": self.guest_access_enabled,
                "relay_locked": self.relay_locked,
            }

    def admin_state_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "username": self.username,
                "relay_locked": self.relay_locked,
                "guest_access_enabled": self.guest_access_enabled,
                "using_default_password": self.using_default_password,
                "token_version": self.token_version,
                "audit_log": list(reversed(self.audit_log[-MAX_AUDIT_ENTRIES:])),
            }

    def record_audit(self, action: str, detail: str, actor: str = "admin") -> dict[str, Any]:
        now_bdt = current_bdt_datetime()
        entry = {
            "id": f"{int(time.time() * 1000)}-{secrets.token_hex(2)}",
            "ts_iso": now_bdt.isoformat(),
            "time_bdt": now_bdt.strftime("%Y-%m-%d %H:%M:%S"),
            "actor": actor,
            "action": action,
            "detail": detail,
        }
        with self._lock:
            self.audit_log.append(entry)
            self.audit_log = self.audit_log[-MAX_AUDIT_ENTRIES:]
            self._save_local()
        return entry

    def clear_audit_log(self, actor: str = "admin") -> None:
        with self._lock:
            self.audit_log = []
            self._save_local()
        self.record_audit("Audit log cleared", "Previous audit entries cleared", actor=actor)

    def issue_token(self, username: str, role: str, ttl_sec: int | None = None) -> tuple[str, int]:
        now = int(time.time())
        exp = now + (ttl_sec if ttl_sec is not None else self.token_ttl_sec)
        with self._lock:
            payload = {
                "sub": username,
                "role": role,
                "ver": self.token_version,
                "iat": now,
                "exp": exp,
            }
            payload_b64 = _b64url_encode(
                json.dumps(payload, separators=(",", ":")).encode("utf-8")
            )
            sig = hmac.new(self._secret_key, payload_b64.encode("ascii"), hashlib.sha256).digest()
            token = f"{payload_b64}.{_b64url_encode(sig)}"
        return token, exp

    def verify_token(self, token: str) -> AuthPrincipal | None:
        if not token or "." not in token:
            return None
        payload_b64, sig_b64 = token.split(".", 1)
        with self._lock:
            expected_sig = hmac.new(
                self._secret_key, payload_b64.encode("ascii"), hashlib.sha256
            ).digest()
            try:
                provided_sig = _b64url_decode(sig_b64)
            except Exception:
                return None
            if not hmac.compare_digest(expected_sig, provided_sig):
                return None

            try:
                data = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
            except Exception:
                return None

            now = int(time.time())
            if int(data.get("exp", 0)) < now:
                return None
            if int(data.get("ver", 0)) != self.token_version:
                return None
            role = str(data.get("role", ""))
            if role not in {"admin", "guest"}:
                return None
            if role == "guest" and not self.guest_access_enabled:
                return None
            return AuthPrincipal(
                username=str(data.get("sub", role)),
                role=role,
                expires_at=int(data["exp"]),
            )

    def authenticate_admin(
        self, username: str, password: str, remember_me: bool = True
    ) -> tuple[str, int]:
        with self._lock:
            user_ok = hmac.compare_digest(username.strip().lower(), self.username.lower())
            pw_ok = verify_password(password, self._password_hash)
            if not (user_ok and pw_ok):
                raise ValueError("Invalid username or password.")
            ttl = self.token_ttl_sec if remember_me else 12 * 3600
            return self.issue_token(self.username, role="admin", ttl_sec=ttl)

    def authenticate_guest(self) -> tuple[str, int]:
        with self._lock:
            if not self.guest_access_enabled:
                raise PermissionError("Guest read-only access is disabled by administrator.")
            return self.issue_token("guest", role="guest", ttl_sec=12 * 3600)

    def change_password(self, current_password: str, new_password: str, new_username: str | None = None) -> tuple[str, int]:
        if len(new_password) < 6:
            raise ValueError("New password must be at least 6 characters.")
        with self._lock:
            if not verify_password(current_password, self._password_hash):
                raise ValueError("Current password is incorrect.")
            if new_username and new_username.strip():
                clean_user = new_username.strip()
                if len(clean_user) < 2 or len(clean_user) > 32:
                    raise ValueError("Username must be between 2 and 32 characters.")
                self.username = clean_user
            self._password_hash = hash_password(new_password)
            self._password_custom_changed = True
            self._using_default_password = (new_password == DEFAULT_FALLBACK_PASSWORD)
            self.token_version += 1
            self._save_local()
            token, exp = self.issue_token(self.username, role="admin")
        self.record_audit("Credentials updated", "Admin password rotated and old sessions revoked", actor=self.username)
        return token, exp

    def revoke_all_sessions(self) -> tuple[str, int]:
        with self._lock:
            self.token_version += 1
            self._save_local()
            token, exp = self.issue_token(self.username, role="admin")
        self.record_audit("Sessions revoked", "All active browser tokens invalidated", actor=self.username)
        return token, exp

    def set_relay_locked(self, locked: bool, actor: str = "admin") -> bool:
        with self._lock:
            self.relay_locked = bool(locked)
            self._save_local()
        self.record_audit(
            "Relay safety lock enabled" if locked else "Relay safety lock released",
            "Remote ON/OFF switching frozen" if locked else "Remote ON/OFF switching allowed",
            actor=actor,
        )
        return self.relay_locked

    def set_guest_access(self, enabled: bool, actor: str = "admin") -> bool:
        with self._lock:
            self.guest_access_enabled = bool(enabled)
            if not enabled:
                # Bump version only isn't required since verify_token checks guest_access_enabled live
                pass
            self._save_local()
        self.record_audit(
            "Guest read-only enabled" if enabled else "Guest read-only disabled",
            "Visitors may open read-only telemetry view"
            if enabled
            else "Strict single-admin login enforced",
            actor=actor,
        )
        return self.guest_access_enabled


def build_auth_dependencies(manager: AdminSecurityManager):
    """Create FastAPI dependency callables bound to an `AdminSecurityManager`."""

    async def require_viewer_or_admin(
        request: Request,
        creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    ) -> AuthPrincipal:
        token = creds.credentials if creds else request.query_params.get("token", "")
        principal = manager.verify_token(token)
        if principal is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required. Please sign in.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return principal

    async def require_admin(
        principal: AuthPrincipal = Depends(require_viewer_or_admin),
    ) -> AuthPrincipal:
        if principal.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrator privileges required for hardware or system changes.",
            )
        return principal

    return require_viewer_or_admin, require_admin
