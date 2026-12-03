"""Tests del parser de publicaciones (sin navegador ni red)."""

from datetime import datetime
from pathlib import Path

from fbscraper.posts import (
    extract_clean_description,
    extract_post_url_from_html,
    extract_posts_from_html,
    should_skip_text,
)
from fbscraper.storage import clean_url

FIXTURE = Path(__file__).parent / "fixtures" / "page_posts.html"


def load_fixture() -> str:
    return FIXTURE.read_text(encoding="utf-8")


def test_extrae_tres_publicaciones_validas():
    posts = extract_posts_from_html(load_fixture())
    assert len(posts) == 3
    fechas = [p["date"] for p in posts]
    assert "2025-11-24" in fechas
    assert "2025-12-03" in fechas
    assert datetime.now().strftime("%Y-%m-%d") in fechas  # "hace 2 h"


def test_descarta_publicaciones_sin_fecha_o_sin_imagen():
    posts = extract_posts_from_html(load_fixture())
    textos = " ".join(p["text"] for p in posts)
    assert "sin fecha reconocible" not in textos
    assert "sin imagen adjunta" not in textos


def test_no_arrastra_nombre_de_pagina_ni_botones():
    posts = extract_posts_from_html(load_fixture())
    textos = " ".join(p["text"] for p in posts)
    assert "Página de ejemplo" not in textos
    assert "Me gusta" not in textos
    assert "12 comentarios" not in textos


def test_descarta_contenedor_padre_con_varias_fechas():
    posts = extract_posts_from_html(load_fixture())
    textos = [p["text"] for p in posts]
    assert all("arrastra de más" not in t for t in textos)


def test_junta_todas_las_imagenes_del_post():
    posts = extract_posts_from_html(load_fixture())
    primero = next(p for p in posts if p["date"] == "2025-11-24")
    assert len(primero["images"]) == 2
    assert all("scontent" in url for url in primero["images"])
    assert "texto" not in primero["images"][0]


def test_solo_primera_imagen_si_keep_all_images_false():
    posts = extract_posts_from_html(load_fixture(), keep_all_images=False)
    primero = next(p for p in posts if p["date"] == "2025-11-24")
    assert len(primero["images"]) == 1


def test_processed_keys_evita_repetir():
    claves: set = set()
    assert len(extract_posts_from_html(load_fixture(), claves)) == 3
    assert extract_posts_from_html(load_fixture(), claves) == []


def test_estrategia_bg_s4_sin_tracking():
    # Layout viejo: encabezado / texto / imagen son hermanos dentro del post.
    html = """
    <html><body>
      <div class="post">
        <div class="header"><span class="f5">5 oct 2025</span></div>
        <div class="texto">
          <div data-mcomponent="TextArea" data-type="text">
            Texto del post con la estrategia alternativa del muro.
          </div>
        </div>
        <div class="bg-s4 displayed" data-action-id="aid_x">
          <img src="https://scontent.xx.fbcdn.net/v/t39.30808-6/22222_33333_n.jpg?oe=1">
        </div>
      </div>
    </body></html>
    """
    posts = extract_posts_from_html(html)
    assert len(posts) == 1
    assert posts[0]["date"] == "2025-10-05"
    assert "estrategia alternativa" in posts[0]["text"]


def test_min_text_length_alto_deja_texto_vacio_pero_conserva_post():
    posts = extract_posts_from_html(load_fixture(), min_text_length=200)
    assert len(posts) == 3
    assert all(p["text"] == "" for p in posts)


def test_should_skip_text():
    assert should_skip_text("Ok") is True
    assert should_skip_text("12 comentarios") is True
    assert should_skip_text("Me gusta") is True
    assert should_skip_text("24 nov 2025") is True
    assert should_skip_text("Llegaron las laptops nuevas hoy") is False


def test_extract_clean_description_descarta_fechas_sueltas():
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(
        """
        <div class="post">
          <div class="bg-s10"><div class="bg-s8"><span class="f5">24 nov 2025</span></div></div>
          <div data-mcomponent="TextArea" data-type="text">Texto real de la publicación.</div>
        </div>
        """,
        "lxml",
    )
    container = soup.find("div", class_="post")
    assert extract_clean_description(container) == "Texto real de la publicación."


def test_extract_post_url_from_html():
    html = """
    <html><body>
      <div>
        <a href="https://www.facebook.com/pagina/posts/1234567890?__tn__=x">
          <span class="f5">24 nov 2025</span>
        </a>
      </div>
    </body></html>
    """
    url = extract_post_url_from_html(html, "2025-11-24", "24 nov 2025")
    assert "posts/1234567890" in url
    assert "__tn__" not in url


def test_post_id_from_url():
    from fbscraper.posts import post_id_from_url

    assert post_id_from_url("https://www.facebook.com/pagina/posts/1234567890") == "1234567890"
    assert post_id_from_url("https://www.facebook.com/permalink.php?story_fbid=987654321&id=1") == "987654321"
    assert post_id_from_url("https://www.facebook.com/photo.php?fbid=555&set=a.1") == "555"
    assert post_id_from_url("https://www.facebook.com/pagina/") == ""


def test_clean_url_quita_tracking():
    assert clean_url(
        "https://www.facebook.com/pagina/posts/123?__cft__[0]=abc&__tn__=R"
    ) == "https://www.facebook.com/pagina/posts/123"
