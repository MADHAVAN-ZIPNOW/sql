import pytest

from app.core.crypto import CryptoError, decrypt_secret, encrypt_secret


def test_roundtrip_and_format():
    ct = encrypt_secret("s3cret-pw", aad=b"ctx")
    assert ct.startswith("v1.k1.") and "s3cret-pw" not in ct
    assert decrypt_secret(ct, aad=b"ctx") == "s3cret-pw"


def test_ciphertexts_are_randomized():
    assert encrypt_secret("same") != encrypt_secret("same")


def test_wrong_aad_rejected():
    ct = encrypt_secret("pw", aad=b"conn-1")
    with pytest.raises(CryptoError):
        decrypt_secret(ct, aad=b"conn-2")


def test_tampering_rejected():
    ct = encrypt_secret("pw")
    head, last = ct.rsplit(".", 1)
    bad = head + "." + ("A" if last[0] != "A" else "B") + last[1:]
    with pytest.raises(CryptoError):
        decrypt_secret(bad)
    with pytest.raises(CryptoError):
        decrypt_secret("garbage")


def test_ssrf_blocklist():
    import ipaddress
    from app.core.net import _is_blocked
    for ip in ["127.0.0.1", "10.1.2.3", "192.168.0.5", "172.16.0.1", "169.254.169.254", "::1", "0.0.0.0", "::ffff:10.0.0.1"]:
        assert _is_blocked(ipaddress.ip_address(ip)), ip
    assert not _is_blocked(ipaddress.ip_address("8.8.8.8"))
