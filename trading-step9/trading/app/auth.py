"""One owner password (scrypt hash) and signed 30-day session cookie."""
import hashlib, hmac, json, os, secrets, time

PATH = "data/auth.json"

def load():
    try:
        with open(PATH) as f: return json.load(f)
    except FileNotFoundError:
        return None

def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

def create(password):
    salt = secrets.token_hex(16)
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with os.fdopen(os.open(PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"salt": salt, "hash": digest(password, salt), "key": secrets.token_hex(32)}, f)

def check(password):
    d = load()
    return bool(d) and hmac.compare_digest(digest(password, d["salt"]), d["hash"])

def sign(text, key):
    return hmac.new(bytes.fromhex(key), text.encode(), "sha256").hexdigest()

def token(now=None):
    expiry = str(int((now or time.time()) + 30 * 86400))
    return f"{expiry}.{sign(expiry, load()['key'])}"

def valid(value, now=None):
    d = load()
    if not d or not value or "." not in value: return False
    expiry, sig = value.split(".", 1)
    return hmac.compare_digest(sig.encode(), sign(expiry, d["key"]).encode()) and int(expiry) > (now or time.time())

def change(current, new):
    """Change the owner password. The session key is renewed too, so every other logged-in device must log in again.
    Returns False (nothing changed) when the current password is wrong or the new one is shorter than 8 characters."""
    if not check(current) or len(new) < 8: return False
    salt = secrets.token_hex(16)
    tmp = PATH + ".tmp"
    if os.path.exists(tmp): os.remove(tmp)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"salt": salt, "hash": digest(new, salt), "key": secrets.token_hex(32)}, f)
    os.replace(tmp, PATH)
    return True
