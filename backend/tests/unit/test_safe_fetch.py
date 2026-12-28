import httpx
import pytest

from finsight_mcp.web import safe_fetch as sf


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(sf, "GAP_SECONDS", 0)
    sf._robots.clear()


@pytest.mark.parametrize("url", ["http://127.0.0.1/x", "http://localhost:27017/", "http://10.0.0.5/", "http://[::1]/",
                                 "http://169.254.169.254/latest/meta-data", "file:///etc/passwd", "ftp://example.com/x",
                                 "http://0.0.0.0/"])
async def test_private_addresses_and_schemes_are_refused(url):
    with pytest.raises(sf.BlockedAddress):
        await sf.safe_fetch(url)


async def test_decimal_ip_is_refused():
    with pytest.raises(sf.FetchError):  # Windows cannot resolve it; Linux resolves it to 127.0.0.1
        await sf.safe_fetch("http://2130706433/")


def site(handler):
    return httpx.MockTransport(lambda r: httpx.Response(404) if r.url.path == "/robots.txt" else handler(r))


async def test_redirect_to_a_private_address_is_refused():
    t = site(lambda r: httpx.Response(302, headers={"location": "http://127.0.0.1/secret"}))
    with pytest.raises(sf.BlockedAddress):
        await sf.safe_fetch("http://93.184.215.14/", transport=t)


async def test_size_limit_and_status():
    t = site(lambda r: httpx.Response(200, content=b"x" * 2000))
    with pytest.raises(sf.FetchError, match="larger"):
        await sf.safe_fetch("http://93.184.215.14/", transport=t, max_bytes=1000)
    with pytest.raises(sf.FetchError, match="HTTP 403"):
        await sf.safe_fetch("http://93.184.215.14/", transport=site(lambda r: httpx.Response(403)))


async def test_robots_txt_is_respected():
    t = httpx.MockTransport(lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /private/")
                            if r.url.path == "/robots.txt" else httpx.Response(200, text="ok"))
    assert (await sf.safe_fetch("http://93.184.215.14/a", transport=t)).content == b"ok"
    with pytest.raises(sf.FetchError, match="robots"):
        await sf.safe_fetch("http://93.184.215.14/private/a", transport=t)
