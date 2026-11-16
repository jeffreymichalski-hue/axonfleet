"""Users, roles and permissions, password hashing. Standard library only.

Five levels, lowest to highest:
  view_only     the dashboard, robots, groups and the list of configurations - no parameter values, no audit
  view          everything that can be read: parameter values, diffs, change requests, deployments, the audit trail
  limited_edit  create and edit development versions, request changes to a candidate, deploy development versions to lab robots
  manager       review and approve changes, promote / release / retire versions, deploy candidates to testing groups and releases anywhere,
                manage robots and groups
  admin         users, sync, policy, and the override of a two-person rule (always with a recorded reason)
"""
import hashlib
import hmac
import secrets

ROLES = ("view_only", "view", "limited_edit", "manager", "admin")
RANK = {r: i for i, r in enumerate(ROLES)}
LABELS = {"view_only": "View only", "view": "View", "limited_edit": "Limited edit", "manager": "Manager", "admin": "Admin"}

PERMISSIONS = {
    "dashboard.view": "view_only", "robots.view": "view_only", "groups.view": "view_only", "versions.list": "view_only",
    "versions.read": "view", "diff.view": "view", "changes.view": "view", "deployments.view": "view", "audit.view": "view",
    "versions.create": "limited_edit", "versions.edit_dev": "limited_edit", "changes.request": "limited_edit", "deploy.dev": "limited_edit",
    "changes.review": "manager", "versions.promote": "manager", "versions.release": "manager", "versions.retire": "manager",
    "deploy.candidate": "manager", "deploy.release": "manager", "groups.manage": "manager", "robots.manage": "manager",
    "users.manage": "admin", "sync.manage": "admin", "policy.manage": "admin", "admin.override": "admin",
}
ITERATIONS = 200_000


def can(role: str, action: str) -> bool:
    need = PERMISSIONS.get(action)
    return need is not None and role in RANK and RANK[role] >= RANK[need]


def permissions_of(role: str):
    return sorted(a for a in PERMISSIONS if can(role, a))


def hash_password(password: str, salt: str = None):
    """(salt hex, hash hex): PBKDF2-HMAC-SHA256."""
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS)
    return salt, h.hex()


def verify_password(password: str, salt: str, pw_hash: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt)[1], pw_hash)


FIRST_LOGIN = ("admin", "admin")          # the first administrator may be admin / admin; the Users page warns until it is changed


def check_password_rules(password: str, username: str = None):
    if (username, password) == FIRST_LOGIN:
        return None
    if len(password) < 8:
        return "a password needs at least 8 characters"
    return None
