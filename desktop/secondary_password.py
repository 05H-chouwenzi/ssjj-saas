"""Personal reference field, isolated from all automation/login logic."""
from desktop.credentials import CredentialStore

_KEY = 'game-secondary-reference'


def save_secondary_password(password):
    CredentialStore.windows().save(_KEY, '', password)


def load_secondary_password():
    entry = CredentialStore.windows().get(_KEY)
    return entry.password if entry is not None else ''
