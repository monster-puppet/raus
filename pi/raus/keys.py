"""Who is who: the machine's own keys, the codes for connecting, and what a connected app may do."""
import base64
import datetime
import hashlib
import hmac
import ipaddress
import os
import secrets
import socket
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import NameOID

ALPHABET = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'              # for codes: no 0 O 1 I, they look alike

# Every right, with the words that the owner reads when he ticks it.
RIGHTS = {
    'status.read': 'See what it is doing',
    'results.read': 'See results of all batches',
    'pictures.read': 'See pictures of removed beans',
    'health.read': 'See errors and condition',
    'run.start': 'Start sorting',
    'run.stop': 'Stop sorting',
    'queue.write': 'Fill its own queue',
    'profiles.write': 'Change settings of bean profiles',
}


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def b64(data):
    return base64.b64encode(data).decode()


# ---- the machine itself
def private(path, make):
    """Reads a secret file, or makes it once. Only the owner of the Pi may read it."""
    if not os.path.exists(path):
        write_whole(path, make(), 0o600)
    with open(path, 'rb') as f:
        return f.read()


def write_whole(path, data, mode=0o644):
    """The file is there whole or not at all, also after a power cut."""
    handle = os.open(path + '.new', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(handle, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + '.new', path)


def pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def fingerprint_of(public_key):
    return sha(public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))


def pin(certificate):
    """Fingerprint of the key inside a certificate: it stays the same when the certificate is renewed."""
    return fingerprint_of(certificate.public_key())


class Machine:
    """The two keys of this machine: one says who it is, the other is for https at home.

    id: the name that services know it by. public: the public half of the first key.
    keyfile, certfile: what the https door needs. pin: the fingerprint that apps at home check.
    """

    def __init__(self, folder):
        identity = private(os.path.join(folder, 'machine.key'), lambda: pem(ed25519.Ed25519PrivateKey.generate()))
        self.key = serialization.load_pem_private_key(identity, None)
        self.public = b64(self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
        self.id = 'raus-' + sha(base64.b64decode(self.public))[:16]
        self.keyfile = os.path.join(folder, 'https.key')
        self.certfile = os.path.join(folder, 'https.crt')
        door_key = private(self.keyfile, lambda: pem(ec.generate_private_key(ec.SECP256R1())))
        self.pin = pin(self._certificate(serialization.load_pem_private_key(door_key, None)))

    def _certificate(self, key):
        """The certificate for https. A new one is made when there is none, or when it soon runs out."""
        now = datetime.datetime.now(datetime.timezone.utc)
        certificate = self._read_certificate(key)
        if certificate is not None:
            # older versions of the library only know not_valid_after, without a time zone
            end = getattr(certificate, 'not_valid_after_utc', None) or certificate.not_valid_after.replace(tzinfo=datetime.timezone.utc)
            if end >= now + datetime.timedelta(60):
                return certificate
        host = socket.gethostname()
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, self.id)])
        names = [x509.DNSName(host), x509.DNSName(host + '.local'), x509.DNSName('localhost'),
                 x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]
        certificate = (x509.CertificateBuilder()
                       .subject_name(name).issuer_name(name).public_key(key.public_key())
                       .serial_number(x509.random_serial_number())
                       .not_valid_before(now - datetime.timedelta(400)).not_valid_after(now + datetime.timedelta(3650))
                       .add_extension(x509.SubjectAlternativeName(names), False)
                       .add_extension(x509.BasicConstraints(True, 0), True)
                       .sign(key, hashes.SHA256()))
        write_whole(self.certfile, certificate.public_bytes(serialization.Encoding.PEM))
        return certificate

    def _read_certificate(self, key):
        """The certificate on the disk, if it can be read and belongs to this key."""
        try:
            with open(self.certfile, 'rb') as f:
                certificate = x509.load_pem_x509_certificate(f.read())
            fits = pin(certificate) == fingerprint_of(key.public_key())
        except Exception:                                  # none yet, or cut short by a power cut: a new one is made
            return None
        if not fits:
            print('The certificate for https belonged to another key. A new one is made: apps at home may have to be connected again.', flush=True)
        return certificate if fits else None

    def sign(self, origin, nonce):
        """Shows a service that this is the real machine. The address of the service is part of it,
        so that nobody can pass the signature on to another service."""
        return b64(self.key.sign(f'raus-link-v1\n{origin}\n{self.id}\n{nonce}'.encode()))


def check(public, machine, origin, nonce, signature):
    """What a service does to be sure that it talks to this machine."""
    try:
        raw = base64.b64decode(public)
        if machine != 'raus-' + sha(raw)[:16]:
            return False
        message = f'raus-link-v1\n{origin}\n{machine}\n{nonce}'.encode()
        ed25519.Ed25519PublicKey.from_public_bytes(raw).verify(base64.b64decode(signature), message)
        return True
    except Exception:
        return False


# ---- codes for connecting
def proof(code, salt, fingerprint):
    """An app at home shows with this that it knows the code AND that it talks to the real machine,
    without sending the code."""
    key = hashlib.scrypt(code.replace('-', '').upper().encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1, dklen=32)
    return hmac.new(key, fingerprint.encode(), hashlib.sha256).hexdigest()


class Code:
    """A code on the touchscreen: good for 5 minutes and 5 attempts, and used once."""
    LIFE = 300

    def __init__(self, now=time.monotonic):
        self.now = now
        self.code = ''.join(secrets.choice(ALPHABET) for _ in range(8))
        self.salt = secrets.token_hex(16)
        self.end = now() + self.LIFE
        self.tries = 5
        self._lock = threading.Lock()                      # attempts are counted one after the other, also when they come together

    @property
    def text(self):
        return self.code[:4] + '-' + self.code[4:]

    def alive(self):
        return self.tries > 0 and self.now() < self.end

    def spend(self):
        self.tries = 0

    def right(self, code=None, given_proof=None, fingerprint=''):
        """Is this the code (typed on a phone), or a proof of it (from an app)? Every call uses up one attempt."""
        with self._lock:
            if not self.alive():
                return False
            self.tries -= 1
        if given_proof:
            given = str(given_proof)[:100].encode('ascii', 'replace').decode()
            right = hmac.compare_digest(proof(self.code, self.salt, fingerprint), given)
        else:
            typed = str(code or '')[:20].replace('-', '').replace(' ', '').upper()
            right = hmac.compare_digest(self.code.encode(), typed.encode())
        if right:
            self.spend()
        return right
