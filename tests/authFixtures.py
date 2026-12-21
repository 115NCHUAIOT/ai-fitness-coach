"""Temporary whitelist helpers; legacy Access fixture names stay inert."""
from contextlib import nullcontext
from pathlib import Path


def whitelist_file(directory, *emails):
    path = Path(directory) / 'whiteList.txt'
    path.write_text('\n'.join(emails or ('test@gmail.com',)) + '\n', encoding='utf-8')
    return str(path)


def access_headers(email='test@gmail.com', *, expires_at=None):
    return {}


def access_verifier():
    return nullcontext()
