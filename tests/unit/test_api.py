import httpx

from deal_hunter.api.main import app


async def test_health_endpoint_returns_ok() -> None:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        resp = await c.get("/health")
    assert resp.status_code == 200 and resp.json() == {"status": "ok"}
