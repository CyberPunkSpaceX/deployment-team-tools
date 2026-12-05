import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("ADMIN_PASSWORD", "pw")
os.environ.setdefault("API_TOKEN", "tok")
