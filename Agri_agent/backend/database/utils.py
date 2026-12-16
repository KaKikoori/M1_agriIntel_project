import os
from datetime import datetime, timedelta, timezone
from typing import Optional
from jose import JWTError, jwt
from passlib.context import CryptContext

# 1. Initialize password hashing context with bcrypt
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# 2. Unified JWT config (keep names consistent with .env keys)
# Note: auth.py references SECRET_KEY-related config, keep naming consistent here
SECRET_KEY = os.getenv("SECRET_KEY", "agri_ai_secure_fallback_key_2026")
ALGORITHM = "HS256"  # Fixed to avoid mismatched encode/decode algorithms
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 1440))

def get_password_hash(password: str) -> str:
    """Convert plaintext password to a hash for storage."""
    return pwd_context.hash(str(password)[:72])

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify plaintext password against the stored hash."""
    try:
        return pwd_context.verify(str(plain_password)[:72], hashed_password)
    except Exception:
        return False

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Create a JWT access token."""
    to_encode = data.copy()

    # Use timezone-aware timestamp
    now = datetime.now(timezone.utc)

    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)

    # Add expiration (exp) and issued-at (iat) to payload
    to_encode.update({
        "exp": expire,
        "iat": now,
        "sub": str(data.get("sub", ""))  # Ensure sub exists
    })

    # Sign and return token string
    # Explicitly use configured SECRET_KEY and ALGORITHM
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
