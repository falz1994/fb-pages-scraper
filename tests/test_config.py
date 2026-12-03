"""Tests de configuración, pages.txt y cookies."""

import json

import pytest

from fbscraper.config import Config, load_pages, normalize_page_url
from fbscraper.session import (
    has_session_cookies,
    is_wall,
    read_netscape,
    write_netscape,
)


def test_pages_txt_con_comentarios_nombres_y_duplicados(tmp_path):
    path = tmp_path / "pages.txt"
    path.write_text(
        "# comentario\n"
        "https://www.facebook.com/pagina-uno\n"
        "https://www.facebook.com/pagina-dos\tNombre Dos\n"
        "https://www.facebook.com/pagina-tres | Nombre Tres\n"
        "https://www.facebook.com/pagina-uno/?locale=es_LA\n"
        "\n",
        encoding="utf-8",
    )
    pages = load_pages(path)
    assert [p.url for p in pages] == [
        "https://www.facebook.com/pagina-uno",
        "https://www.facebook.com/pagina-dos",
        "https://www.facebook.com/pagina-tres",
    ]
    assert pages[1].name == "Nombre Dos"
    assert pages[2].name == "Nombre Tres"


def test_normalize_page_url():
    assert normalize_page_url("facebook.com/foo") == "https://www.facebook.com/foo"
    assert normalize_page_url("https://www.facebook.com/foo/?locale=es_LA") == \
        "https://www.facebook.com/foo"
    assert normalize_page_url("https://www.facebook.com/profile.php?id=123&ref=x") == \
        "https://www.facebook.com/profile.php?id=123"
    assert normalize_page_url("https://example.com/foo") == ""
    assert normalize_page_url("") == ""


def test_config_toml_y_overrides(tmp_path):
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(
        """
        pages_file = "pages.txt"
        output_dir = "salida"
        workers = 3
        headless = false
        delay_between_pages = [1.0, 2.0]
        proxy = "http://h:1"
        proxy_enabled = true
        """,
        encoding="utf-8",
    )
    cfg = Config.load(cfg_file, overrides={"workers": 5, "headless": None})
    assert cfg.workers == 5
    assert cfg.headless is False
    assert cfg.delay_between_pages == (1.0, 2.0)
    assert cfg.proxy_enabled is True
    assert cfg.output_dir == str((tmp_path / "salida").resolve())
    assert cfg.pages_file == str((tmp_path / "pages.txt").resolve())


def test_config_json(tmp_path):
    data = {"general": {"workers": 4}, "proxy": {"proxy": "http://x:2"}}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    cfg = Config.load(path)
    assert cfg.workers == 4
    assert cfg.proxy == "http://x:2"


def test_config_archivo_inexistente():
    with pytest.raises(FileNotFoundError):
        Config.load("/tmp/no-existe-config.toml")


def test_cookies_netscape_round_trip(tmp_path):
    cookies = [
        {"name": "c_user", "value": "123", "domain": ".facebook.com", "path": "/",
         "secure": True, "expires": 1900000000},
        {"name": "xs", "value": "abc", "domain": ".facebook.com", "path": "/",
         "secure": True, "expires": 1900000000},
    ]
    path = tmp_path / "cookies.txt"
    assert write_netscape(cookies, path) == 2
    back = read_netscape(path)
    assert {c["name"] for c in back} == {"c_user", "xs"}
    assert has_session_cookies(back) is True
    assert back[0]["secure"] is True


def test_is_wall():
    assert is_wall(url="https://www.facebook.com/checkpoint/123") is True
    assert is_wall(html='<input id="m_login_email"><input id="m_login_password">') is True
    assert is_wall(title="Iniciar sesión en Facebook") is True
    assert is_wall(html="<html><body>Publicaciones de la página</body></html>") is False
