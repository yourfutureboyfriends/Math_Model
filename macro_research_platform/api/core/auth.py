"""Authentication utilities."""

import hashlib
import logging
import sqlite3
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
from jose import jwt

from api.config import JWT_SECRET, JWT_ALGORITHM, ACCESS_TOKEN_EXPIRE_MINUTES
from api.core.clock import utcnow

logger = logging.getLogger(__name__)


def prehash_password(password: str) -> str:
    """Pre-hash password to work within bcrypt's 72-byte limit."""
    return hashlib.sha256(password.encode()).hexdigest()[:32]


def get_password_hash(password: str) -> str:
    """Hash a password using bcrypt with pre-hashing."""
    prehashed = prehash_password(password)
    return bcrypt.hashpw(prehashed.encode(), bcrypt.gensalt()).decode()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    prehashed = prehash_password(plain_password)
    return bcrypt.checkpw(prehashed.encode(), hashed_password.encode())


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Create a JWT access token."""
    to_encode = data.copy()
    if expires_delta:
        expire = utcnow() + expires_delta
    else:
        expire = utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, JWT_SECRET, algorithm=JWT_ALGORITHM)


def get_db_path() -> str:
    """Get absolute path to database file."""
    import os
    # An explicit absolute sqlite DATABASE_URL (e.g. an isolated operations drill) selects the same file the rest of
    # the app uses; otherwise the database is in the api/ directory relative to this file, as before.
    url = os.environ.get("DATABASE_URL", "")
    if url.startswith("sqlite:////"):
        return url[len("sqlite:///"):]
    db_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(db_dir, "macro_terminal.db")


# Identity resolution and endpoint authorization live in api/core/access.py -- current_user
# for the verified user on a request, require_roles for the role check. What remains here is
# the credential crypto and the users-table bootstrap those depend on.
def init_users_table():
    """Create users table and seed default users if empty."""
    try:
        db_path = get_db_path()
        conn = sqlite3.connect(db_path)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                hashed_password TEXT NOT NULL,
                role TEXT NOT NULL,
                display_name TEXT,
                created_at TEXT DEFAULT (datetime('now')),
                last_login TEXT
            )
        """
        )

        cursor = conn.execute("SELECT COUNT(*) FROM users")
        count = cursor.fetchone()[0]

        if count == 0:
            default_users = [
                ("admin", get_password_hash("admin123"), "admin", "Administrator"),
                ("pm", get_password_hash("pm123"), "pm", "Portfolio Manager"),
                ("analyst", get_password_hash("analyst123"), "analyst", "Macro Analyst"),
                ("risk", get_password_hash("risk123"), "risk", "Risk Officer"),
                ("quant", get_password_hash("quant123"), "quant", "Quant Researcher"),
            ]
            conn.executemany(
                """
                INSERT INTO users (username, hashed_password, role, display_name)
                VALUES (?, ?, ?, ?)
            """,
                default_users,
            )
            conn.commit()
            logger.info("[AUTH] Seeded 5 default users")

        conn.close()
    except Exception as e:
        logger.warning(f"[AUTH] Users table init failed: {e}")
