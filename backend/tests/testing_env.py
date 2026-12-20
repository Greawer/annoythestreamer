"""Imported by every test module before the backend code.

The backend connects to MongoDB while it is imported. Tests use in-memory
stand-ins or the disposable server in ATS_TEST_MONGODB_URI, so point the
default connection at a closed port that fails fast instead of waiting for a
real server, and never read a real connection string from the environment.
"""
import os

os.environ.pop("ATS_MONGODB_URI_FILE", None)
os.environ["ATS_MONGODB_URI"] = (
    "mongodb://127.0.0.1:9/?serverSelectionTimeoutMS=100&connectTimeoutMS=100"
)
