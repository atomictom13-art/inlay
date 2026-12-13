import base64
import time

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from inlay.telnyx_api import say_texml, stream_texml, transfer_call, verify_signature


def _keys():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private, base64.b64encode(public).decode()


def test_signature_roundtrip():
    private, public = _keys()
    ts = str(int(time.time()))
    body = b'{"x":1}'
    sig = base64.b64encode(private.sign(f"{ts}|".encode() + body)).decode()
    assert verify_signature(public, body, sig, ts)
    assert not verify_signature(public, b"anders", sig, ts)
    assert not verify_signature(public, body, sig, str(int(time.time()) - 3600))
    assert not verify_signature(public, body, None, ts)
    assert not verify_signature(public, body, "kaputt", ts)


def test_stream_texml_escapes_url():
    xml = stream_texml("inlay.example.de", "werk statt", "a&b")
    assert 'url="wss://inlay.example.de/ws?tenant=werk+statt&amp;token=a%26b"' in xml
    assert 'bidirectionalMode="rtp"' in xml


def test_say_texml():
    assert "<Say language=\"de-DE\">a &lt; b</Say>" in say_texml("a < b")


async def test_transfer_call():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await transfer_call("KEY", "v3:abc", "+4930", client)
    assert seen["url"].endswith("/v2/calls/v3:abc/actions/transfer")
    assert seen["auth"] == "Bearer KEY"

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(422, json={}))
    ) as client:
        assert not await transfer_call("KEY", "v3:abc", "+4930", client)
