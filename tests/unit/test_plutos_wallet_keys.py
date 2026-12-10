"""The wallet's public key: which forms are read, which addresses come out of them, and
which forms are refused with a reason.

The keys are the published test vectors of the standards that define the address kinds
(BIP 44, 49, 84 and 86: the wallet of the words "abandon … about", which holds nothing
of anybody's). The expected addresses are the ones those documents print.
"""

import pytest

from plutos.collectors import wallet
from plutos.secrets import InvalidSecret, SecretStore

LEGACY = (
    "xpub6BosfCnifzxcFwrSzQiqu2DBVTshkCXacvNsWGYJVVhhawA7d4R5WSWGFNbi8Aw6ZRc1brxMyWMzG3DS"
    "SSSoekkudhUd9yLb6qx39T9nMdj"
)
WRAPPED = (
    "ypub6Ww3ibxVfGzLrAH1PNcjyAWenMTbbAosGNB6VvmSEgytSER9azLDWCxoJwW7Ke7icmizBMXrzBx9979F"
    "faHxHcrArf3zbeJJJUZPf663zsP"
)
SEGWIT = (
    "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868RvUU"
    "kgDKf31mGDtKsAYz2oz2AGutZYs"
)
SEGWIT_AS_XPUB = (
    "xpub6CatWdiZiodmUeTDp8LT5or8nmbKNcuyvz7WyksVFkKB4RHwCD3XyuvPEbvqAQY3rAPshWcMLoP2fMFM"
    "KHPJ4ZeZXYVUhLv1VMrjPC7PW6V"
)
TAPROOT = (
    "xpub6BgBgsespWvERF3LHQu6CnqdvfEvtMcQjYrcRzx53QJjSxarj2afYWcLteoGVky7D3UKDP9QyrLprQ3V"
    "CECoY49yfdDEHGCtMMj92pReUsQ"
)
FIRST_SEGWIT = "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"


def first(typed: str) -> tuple[str, str, str]:
    (account,) = wallet.accounts(typed)
    return account.form.value, account.address(0, 0), account.address(1, 0)


def test_a_zpub_gives_the_addresses_that_begin_with_bc1q():
    assert first(SEGWIT) == (
        "wpkh",
        FIRST_SEGWIT,
        "bc1q8c6fshw2dlwun7ekn9qwf37cu2rn755upcp6el",
    )
    (account,) = wallet.accounts(SEGWIT)
    assert account.address(0, 1) == "bc1qnjg0jd8228aq7egyzacy8cys3knf9xvrerkf9g"


def test_a_ypub_gives_the_addresses_that_begin_with_3():
    form, receive, _ = first(WRAPPED)
    assert (form, receive) == ("sh(wpkh)", "37VucYSaXLCAsxYyAPfbSi9eh4iEcbShgf")


def test_an_xpub_says_its_kind_of_address_by_what_stands_around_it():
    assert first(f"pkh({LEGACY})")[:2] == ("pkh", "1LqBGSKuX5yYUonjxT5qGfpUsXKYYWeabA")
    assert first(f"tr({TAPROOT})") == (
        "tr",
        "bc1p5cyxnuxmeuwuvkwfem96lqzszd02n6xdcjrs20cac6yqjjwudpxqkedrcr",
        "bc1p3qkhfews2uk44qtvauqyr2ttdsw7svhkl9nkm9s9c3x4ax5h60wqwruhk7",
    )
    assert first(f"wpkh({SEGWIT_AS_XPUB})")[1] == FIRST_SEGWIT
    assert first(f"sh(wpkh({SEGWIT_AS_XPUB}))")[0] == "sh(wpkh)"


@pytest.mark.parametrize(
    "typed",
    [
        f"wpkh({SEGWIT_AS_XPUB}/0/*)",
        f"wpkh({SEGWIT_AS_XPUB}/1/*)",
        f"wpkh({SEGWIT_AS_XPUB}/<0;1>/*)",
        f"wpkh([73c5da0a/84h/0h/0h]{SEGWIT_AS_XPUB}/<0;1>/*)#abcdefgh",
        f"wpkh([73c5da0a/84'/0'/0']{SEGWIT_AS_XPUB})",
        f"  {SEGWIT}\n",
    ],
)
def test_what_a_wallet_app_writes_around_the_key_is_read(typed):
    # origin, the two chains and the checksum, as wallet apps export them: the receive
    # and the change chain are always worked out here, whichever one the text names
    form, receive, change = first(typed)
    assert (form, receive) == ("wpkh", FIRST_SEGWIT)
    assert change == "bc1q8c6fshw2dlwun7ekn9qwf37cu2rn755upcp6el"


def test_several_keys_are_several_accounts_of_one_wallet():
    got = wallet.accounts(f"{SEGWIT} tr({TAPROOT})")
    assert [account.form.value for account in got] == ["wpkh", "tr"]


def test_the_script_hash_is_the_one_the_electrum_protocol_documents():
    # the protocol's own example: the first address ever paid to and its script hash
    script = bytes.fromhex(
        "4104678afdb0fe5548271967f1a67130b7105cd6a828e03909a67962e0ea1f61deb649f6bc3f4cef"
        "38c4f35504e51ec112de5c384df7ba0b8d578a4c702b6bf11d5fac"
    )
    assert wallet.script_hash(script) == (
        "740485f380ff6379d11ef6fe7d7cdd68aea7f8bd0d953d9fdf3531fb7d531833"
    )


PRIVATE = "zprv" + SEGWIT[4:]  # not a key of anything: only the first letters matter


@pytest.mark.parametrize(
    ("typed", "reason"),
    [
        (SEGWIT_AS_XPUB, wallet.NO_KIND),
        (PRIVATE, wallet.PRIVATE),
        (f"wpkh({PRIVATE})", wallet.PRIVATE),
        (f"{SEGWIT} {PRIVATE}", wallet.PRIVATE),
        ("tpub" + SEGWIT[4:], wallet.TESTNET),
        ("Zpub" + SEGWIT[4:], wallet.SEVERAL_SIGNERS),
        (f"wsh(multi(2,{SEGWIT_AS_XPUB},{TAPROOT}))", wallet.NOT_SUPPORTED),
        (f"wpkh({SEGWIT_AS_XPUB}/0/1/*)", wallet.OTHER_PATH),
        (f"wpkh({SEGWIT_AS_XPUB}/5/*)", wallet.OTHER_PATH),
        (f"wpkh({SEGWIT_AS_XPUB}", wallet.NOT_SUPPORTED),
        (f"wpkh({SEGWIT})", wallet.NOT_SUPPORTED),  # the kind of address said twice
        (SEGWIT[:-1] + "a", wallet.NOT_READABLE),  # one character mistyped
        (FIRST_SEGWIT, wallet.NOT_SUPPORTED),  # an address is not a key
        ("hello", wallet.NOT_SUPPORTED),
        ("", wallet.NOT_SUPPORTED),
        (f"{SEGWIT} {SEGWIT}", wallet.TWICE),
    ],
)
def test_a_form_that_is_not_read_is_refused_with_the_reason_and_never_guessed(typed, reason):
    with pytest.raises(wallet.KeyRefused) as refused:
        wallet.accounts(typed)
    assert str(refused.value) == reason
    # the reason is a fixed sentence: nothing of what was typed is in it
    for part in typed.replace("(", " ").replace(")", " ").split():
        if len(part) > 8:
            assert part not in str(refused.value)


def test_settings_refuses_a_private_key_before_it_is_stored(tmp_path):
    store = SecretStore(tmp_path)
    with pytest.raises(InvalidSecret) as refused:
        store.set("wallet_public_key", PRIVATE)
    assert str(refused.value) == wallet.PRIVATE
    assert not store.path.exists()  # nothing was written


def test_settings_stores_a_public_key_it_can_read(tmp_path):
    store = SecretStore(tmp_path)
    status = store.set("wallet_public_key", f"wpkh({SEGWIT_AS_XPUB}/<0;1>/*)")
    assert (status.is_set, status.ending) == (True, ">/*)")
    assert store.get("wallet_public_key") == f"wpkh({SEGWIT_AS_XPUB}/<0;1>/*)"
    with pytest.raises(InvalidSecret) as refused:
        store.set("wallet_public_key", SEGWIT_AS_XPUB)
    assert str(refused.value) == wallet.NO_KIND
