"""Who is who: the machine's own keys, codes for connecting, and keys for apps at home."""
import os, time, hmac, hashlib, secrets, base64, datetime, ipaddress, socket
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import serialization as ser, hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, ec
ABC = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'                    # no 0 O 1 I
RIGHTS = {'status.read': 'See what it is doing', 'results.read': 'See results of all batches', 'pictures.read': 'See pictures of removed beans', 'health.read': 'See errors and condition',
          'run.start': 'Start sorting', 'run.stop': 'Stop sorting', 'queue.write': 'Fill its own queue', 'profiles.write': 'Change settings of bean profiles'}
sha = lambda b: hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()
b64 = lambda b: base64.b64encode(b).decode()
def private(path, make):
    """reads a secret file, or makes it once. Only the owner may read it"""
    if not os.path.exists(path):
        fd = os.open(path + '.new', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'wb') as f: f.write(make()); f.flush(); os.fsync(f.fileno())
        os.replace(path + '.new', path)
    return open(path, 'rb').read()
pem = lambda k: k.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
def pin(cert):
    """fingerprint of the key inside a certificate: stays the same when the certificate is renewed"""
    return sha(cert.public_key().public_bytes(ser.Encoding.DER, ser.PublicFormat.SubjectPublicKeyInfo))
class Machine:
    def __init__(s, folder):
        s.key = ser.load_pem_private_key(private(os.path.join(folder, 'machine.key'), lambda: pem(ed25519.Ed25519PrivateKey.generate())), None)
        s.public = b64(s.key.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)); s.id = 'raus-' + sha(base64.b64decode(s.public))[:16]
        s.keyfile, s.certfile = os.path.join(folder, 'https.key'), os.path.join(folder, 'https.crt'); k = ser.load_pem_private_key(private(s.keyfile, lambda: pem(ec.generate_private_key(ec.SECP256R1()))), None); c = None
        if os.path.exists(s.certfile): c = x509.load_pem_x509_certificate(open(s.certfile, 'rb').read())
        end = None if c is None else getattr(c, 'not_valid_after_utc', None) or c.not_valid_after.replace(tzinfo=datetime.timezone.utc)      # older versions only know the second one
        if c is None or end < datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(60):
            h = socket.gethostname(); n = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, s.id)]); t = datetime.datetime.now(datetime.timezone.utc)
            c = (x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(x509.random_serial_number()).not_valid_before(t - datetime.timedelta(400)).not_valid_after(t + datetime.timedelta(3650))
                 .add_extension(x509.SubjectAlternativeName([x509.DNSName(h), x509.DNSName(h + '.local'), x509.DNSName('localhost'), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), False)
                 .add_extension(x509.BasicConstraints(True, 0), True).sign(k, hashes.SHA256()))
            open(s.certfile, 'wb').write(c.public_bytes(ser.Encoding.PEM))
        s.pin = pin(c)
    def sign(s, origin, nonce): return b64(s.key.sign(f'raus-link-v1\n{origin}\n{s.id}\n{nonce}'.encode()))
def check(public, machine, origin, nonce, signature):
    """what a service does to be sure that it talks to this machine"""
    try:
        raw = base64.b64decode(public)
        if machine != 'raus-' + sha(raw)[:16]: return False
        ed25519.Ed25519PublicKey.from_public_bytes(raw).verify(base64.b64decode(signature), f'raus-link-v1\n{origin}\n{machine}\n{nonce}'.encode()); return True
    except Exception: return False
def proof(code, salt, fingerprint):
    """an app at home shows with this that it knows the code AND that it talks to the real machine, without sending the code"""
    k = hashlib.scrypt(code.replace('-', '').upper().encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1, dklen=32); return hmac.new(k, fingerprint.encode(), hashlib.sha256).hexdigest()
class Code:
    """a code on the touchscreen: 5 minutes, 5 attempts, used once"""
    LIFE = 300
    def __init__(s, now=time.monotonic): s.now = now; s.code = ''.join(secrets.choice(ABC) for _ in range(8)); s.salt = secrets.token_hex(16); s.end = now() + s.LIFE; s.tries = 5
    @property
    def text(s): return s.code[:4] + '-' + s.code[4:]
    def alive(s): return s.tries > 0 and s.now() < s.end
    def spend(s): s.tries = 0
    def right(s, code=None, prf=None, fingerprint=''):
        if not s.alive(): return False
        s.tries -= 1
        ok = hmac.compare_digest(proof(s.code, s.salt, fingerprint), str(prf)[:100].encode('ascii', 'replace').decode()) if prf else hmac.compare_digest(s.code.encode(), str(code or '')[:20].replace('-', '').replace(' ', '').upper().encode())
        if ok: s.spend()
        return ok
