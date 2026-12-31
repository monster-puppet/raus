"""Where things are: the ports of the two programs, the pages, the data of this machine, the version."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE_FOLDER = os.path.join(HERE, 'page')                   # everything that a browser gets

# The control page (it only listens inside the Pi), the door for phones and apps at home,
# and the connection program as the control page reaches it.
PORT, HTTPS, ADMIN = (int(port) for port in os.environ.get('RAUS_PORTS', '8642,8643,8644').split(','))


def data_folder(virtual):
    """Calibration, results, photos and keys are kept outside the program folder: an update leaves them alone."""
    return os.environ.get('RAUS_DATA') or os.path.join(os.path.expanduser('~'), '.raus_pretend' if virtual else '.raus')


def version():
    """The version of the software in this folder."""
    try:
        with open(os.path.join(HERE, '..', 'VERSION'), encoding='utf-8') as f:
            return f.read().strip()
    except OSError:
        return '0.0.0'


def notes(version):
    """What CHANGES.md says about this version. Nothing if the file or the version is not there."""
    try:
        with open(os.path.join(HERE, '..', 'CHANGES.md'), encoding='utf-8') as f:
            parts = f.read().split('\n## ')
    except OSError:
        return ''
    return next((part.partition('\n')[2].strip() for part in parts if part.partition('\n')[0].strip() == version), '')
