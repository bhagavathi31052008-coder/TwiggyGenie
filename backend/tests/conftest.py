import os

os.environ.setdefault("JWT_SECRET", "test-only-secret-key-longer-than-thirty-two-characters")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_auth.db")
os.environ.setdefault("SIMULATOR_KEY", "test-simulator-key")
