"""Explicit local setup for DEMO credentials. No browser or command-line secrets."""
import getpass
import json
import re
import sys

SERVICE='BinanceQuantAI/demo-fapi'
USER='testnet-only'


def store():
    if sys.platform=='linux':
        from keyring.backends.SecretService import Keyring
    elif sys.platform=='win32':
        from keyring.backends.Windows import WinVaultKeyring as Keyring
    elif sys.platform=='darwin':
        from keyring.backends.macOS import Keyring
    else:
        raise RuntimeError('No supported OS key store')
    return Keyring()


def validate(pair):
    if not isinstance(pair,list) or len(pair)!=2 or not all(
        isinstance(s,str) and re.fullmatch('[A-Za-z0-9_+/.=-]{16,256}',s) for s in pair):
        raise ValueError('Invalid key format')
    return pair


def read():
    return validate(json.loads(store().get_password(SERVICE,USER)))


if __name__=='__main__':
    if sys.argv[1:] not in (['set'],['remove']):
        raise SystemExit('python -m app.demo_keys set | remove')
    try:
        vault=store()
        if sys.argv[1]=='remove':
            vault.delete_password(SERVICE,USER)
        else:
            if not sys.stdin.isatty():
                raise RuntimeError()
            import warnings
            warnings.simplefilter('error',getpass.GetPassWarning)
            pair=validate([getpass.getpass('Testnet API key: '),getpass.getpass('Testnet HMAC secret: ')])
            vault.set_password(SERVICE,USER,json.dumps(pair))
    except Exception:
        raise SystemExit('Не удалось обновить хранилище ОС. Проверьте keyring, сессию и формат ключей.') from None
    print('Готово')
