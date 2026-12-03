"""Tests de las fases auxiliares: fotos de álbum y descarga de imágenes."""

from bs4 import BeautifulSoup

from fbscraper.download import _filename
from fbscraper.photos import _largest_image, _photo_links


def test_photo_links_solo_fotos_de_la_pagina():
    html = """
    <html><body>
      <a href="https://www.facebook.com/pagina/photos/a.1/101">foto 1</a>
      <a href="https://www.facebook.com/pagina/photos/a.1/101?ref=x">foto 1 repetida</a>
      <a href="https://www.facebook.com/pagina/posts/999">post</a>
      <a href="https://www.facebook.com/pagina/videos/888">video</a>
      <a href="https://www.facebook.com/photo.php?fbid=777&set=a.1">foto 2</a>
      <a href="https://example.com/photo/x">externa</a>
      <a href="https://www.facebook.com/pagina/photos/a.1/103">foto 3</a>
    </body></html>
    """
    links = _photo_links(html)
    assert len(links) == 3
    assert all("facebook.com" in url for url in links)
    assert not any("/posts/" in url or "/videos/" in url for url in links)


def test_photo_links_respeta_limite():
    html = "<html><body>" + "".join(
        f'<a href="https://www.facebook.com/pagina/photos/a/1{i}">f</a>' for i in range(10)
    ) + "</body></html>"
    assert len(_photo_links(html, limit=4)) == 4


def test_largest_image_prefiere_la_mas_grande():
    soup = BeautifulSoup(
        """
        <html><head>
          <meta property="og:image" content="https://scontent.xx.fbcdn.net/og.jpg">
        </head><body>
          <img src="https://scontent.xx.fbcdn.net/chica.jpg" style="width:100px">
          <img src="https://scontent.xx.fbcdn.net/grande.jpg" style="width:960px">
          <img src="https://static.xx.fbcdn.net/icono.png" style="width:2000px">
        </body></html>
        """,
        "lxml",
    )
    assert _largest_image(soup) == "https://scontent.xx.fbcdn.net/grande.jpg"


def test_largest_image_usa_og_image_si_no_hay_scontent():
    soup = BeautifulSoup(
        '<html><head><meta property="og:image" content="https://cdn.example/foto.jpg">'
        "</head><body></body></html>",
        "lxml",
    )
    assert _largest_image(soup) == "https://cdn.example/foto.jpg"


def test_nombre_de_archivo_es_determinista_y_unico():
    url_a = "https://scontent.xx.fbcdn.net/a_n.jpg?oe=1"
    url_b = "https://scontent.xx.fbcdn.net/b_n.jpg?oe=1"
    assert _filename(url_a, 1) == _filename(url_a, 1)
    assert _filename(url_a, 1) != _filename(url_b, 1)
    assert _filename(url_a, 2).endswith(".jpg")
