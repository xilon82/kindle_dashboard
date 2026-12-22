"""Test del server HTTP: endpoint reali su porta effimera, senza rendering vero."""

from __future__ import annotations

import threading
import urllib.error
import urllib.request
from datetime import datetime

import pytest
from PIL import Image

from kindle_dashboard import server
from kindle_dashboard.cache import Cache
from kindle_dashboard.config import Config, PanelConfig, ServerConfig
from kindle_dashboard.model import PanelData
from kindle_dashboard.timezone_utils import zone

FAKE_PNG = b"\x89PNG\r\n\x1a\nfake"


class FakeService:
    def __init__(self, *args, **kwargs) -> None:
        pass

    refresh_seconds = 300

    def png(self, height: int | None = None) -> bytes:
        return FAKE_PNG

    def clock(self) -> tuple[int, int, str]:
        # Valori fissi: l'endpoint deve restituirli nell'ordine epoch/offset/istante.
        return 1766433600, 3600, "2026-12-22 21:00:00"


def start(
    tmp_path, monkeypatch, service_cls: type = FakeService
) -> tuple[server.ThreadingHTTPServer, threading.Thread]:
    monkeypatch.setattr(server, "PanelService", service_cls)
    config = Config(server=ServerConfig(host="127.0.0.1", port=0), cache_dir=tmp_path)
    httpd = server.build_server(config, Cache(tmp_path))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread


def test_health_and_panel_endpoints(tmp_path, monkeypatch):
    httpd, thread = start(tmp_path, monkeypatch)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base}/health", timeout=5) as response:
            assert response.status == 200
            assert response.read() == b"ok\n"

        with urllib.request.urlopen(f"{base}/panel.png", timeout=5) as response:
            assert response.status == 200
            assert response.headers["Content-Type"] == "image/png"
            assert response.headers["Cache-Control"] == "no-store"
            assert response.read() == FAKE_PNG
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_next_endpoint_returns_the_refresh_seconds(tmp_path, monkeypatch):
    """Il client nativo usa `/next` come durata della sospensione tra due disegni."""
    httpd, thread = start(tmp_path, monkeypatch)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base}/next", timeout=5) as response:
            assert response.status == 200
            assert response.headers["Content-Type"] == "text/plain; charset=utf-8"
            assert response.read() == b"300\n"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_time_endpoint_returns_epoch_offset_and_stamp(tmp_path, monkeypatch):
    """Il device non ha NTP e il 22/12/2026 mostrava un'ora in più con l'epoch corretto.

    `/time` gli dà i tre valori separati — epoch per l'orologio, offset per il fuso, istante già
    formattato per `date -s` — così non deve convertire nulla con il `date` del BusyBox 1.7.2.
    """
    httpd, thread = start(tmp_path, monkeypatch)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base}/time", timeout=5) as response:
            assert response.status == 200
            assert response.headers["Content-Type"] == "text/plain; charset=utf-8"
            assert response.read() == b"1766433600\n3600\n2026-12-22 21:00:00\n"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_panel_service_clock_uses_the_configured_timezone(tmp_path, monkeypatch):
    """L'offset deve venire dal fuso del pannello, non dal fuso del container (di norma UTC)."""
    monkeypatch.setattr(server, "collect", lambda *args, **kwargs: None)
    config = Config(server=ServerConfig(host="127.0.0.1", port=0), cache_dir=tmp_path)
    service = server.PanelService(config, Cache(tmp_path))

    epoch, offset, stamp = service.clock()
    moment = datetime.now(zone("Europe/Rome"))
    assert abs(epoch - int(moment.timestamp())) <= 5
    assert offset == int(moment.utcoffset().total_seconds())
    parsed = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=zone("Europe/Rome"))
    assert abs(parsed.timestamp() - epoch) <= 1


def test_panel_html_points_at_png_and_autorefreshes(tmp_path, monkeypatch):
    httpd, thread = start(tmp_path, monkeypatch)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base}/panel.html", timeout=5) as response:
            body = response.read().decode("utf-8")
            assert response.headers["Content-Type"] == "text/html; charset=utf-8"
        assert 'http-equiv="refresh" content="300"' in body
        assert 'src="/panel.png?t=' in body
        assert "max-height:100vh" in body
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_second_instance_cannot_steal_the_listening_port(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "PanelService", FakeService)
    first = server.build_server(
        Config(server=ServerConfig(host="127.0.0.1", port=0), cache_dir=tmp_path), Cache(tmp_path)
    )
    port = first.server_address[1]
    try:
        with pytest.raises(OSError):
            second = server.build_server(
                Config(server=ServerConfig(host="127.0.0.1", port=port), cache_dir=tmp_path),
                Cache(tmp_path),
            )
            second.server_close()
    finally:
        first.server_close()


def test_panel_service_guards_against_duplicate_requests(tmp_path, monkeypatch):
    calls = {"count": 0}

    def fake_collect(config, cache):
        calls["count"] += 1
        return PanelData(generated_at=datetime.now(zone("Europe/Rome")), timezone="Europe/Rome")

    monkeypatch.setattr(server, "collect", fake_collect)
    monkeypatch.setattr(server, "render_panel", lambda *args, **kwargs: Image.new("L", (10, 10)))
    config = Config(server=ServerConfig(host="127.0.0.1", port=0), cache_dir=tmp_path)
    service = server.PanelService(config, Cache(tmp_path))

    service.png()
    service.png()
    assert calls["count"] == 1

    service._collected_at -= 10  # oltre la guardia: si raccoglie di nuovo
    service.png()
    assert calls["count"] == 2


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("", None),
        ("t=1", None),
        ("h=800", 800),
        ("t=1&h=801", 801),
        ("h=abc", None),
        ("h=100", None),
        ("h=2000", None),
    ],
)
def test_requested_height_validates_the_query(query, expected):
    assert server.requested_height(query) == expected


def test_panel_png_passes_the_requested_height(tmp_path, monkeypatch):
    heights: list[int | None] = []

    class RecordingService(FakeService):
        def png(self, height: int | None = None) -> bytes:
            heights.append(height)
            return FAKE_PNG

    httpd, thread = start(tmp_path, monkeypatch, RecordingService)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base}/panel.png?t=1&h=800", timeout=5) as response:
            assert response.read() == FAKE_PNG
        with urllib.request.urlopen(f"{base}/panel.png?h=nope", timeout=5) as response:
            assert response.read() == FAKE_PNG
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
    assert heights == [800, None]


def test_panel_service_renders_the_requested_height(tmp_path, monkeypatch):
    sizes: list[tuple[int, int]] = []

    def fake_render(data, size, **kwargs):
        sizes.append(size)
        return Image.new("L", size)

    def fake_collect(config, cache):
        return PanelData(generated_at=datetime.now(zone("Europe/Rome")), timezone="Europe/Rome")

    monkeypatch.setattr(server, "collect", fake_collect)
    monkeypatch.setattr(server, "render_panel", fake_render)
    config = Config(
        panel=PanelConfig(width=600, height=720),
        server=ServerConfig(host="127.0.0.1", port=0),
        cache_dir=tmp_path,
    )
    service = server.PanelService(config, Cache(tmp_path))

    service.png()
    service.png(800)
    assert sizes == [(600, 720), (600, 800)]


def test_unknown_path_returns_404(tmp_path, monkeypatch):
    httpd, thread = start(tmp_path, monkeypatch)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        try:
            urllib.request.urlopen(f"{base}/nope", timeout=5)
        except urllib.error.HTTPError as error:
            assert error.code == 404
        else:
            raise AssertionError("atteso HTTP 404")
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
