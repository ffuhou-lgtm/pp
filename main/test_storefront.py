# -*- coding: utf-8 -*-
"""
Проверки витрины — этап 1 переноса.

    python manage.py test main

Страницы открываются, поиск находит и по артикулу, черновики не видны,
шаблоны проходят строгий CSP, связки стилей и скриптов собраны.
"""

import io
import re
import shutil

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Category, Collection, Product, ProductPhoto, ProductSize, ShopSettings, Store
from .tests import НАСТРОЙКИ, ПАПКА, картинка


def tearDownModule():
    shutil.rmtree(ПАПКА, ignore_errors=True)


@override_settings(**НАСТРОЙКИ)
class ВитринаТест(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.платье = Product.objects.create(
            name="Платье изо льна", category=Category.objects.get(slug="dress"),
            price=5400, is_published=True, care="Лён 100 %\nСтирка при 30°",
        )
        ProductSize.objects.create(product=cls.платье, label="M", stock=2)
        ProductPhoto.objects.create(product=cls.платье, image=картинка())
        cls.платье.collections.add(*Collection.objects.filter(slug__in=("new", "women")))
        # Офис заводит миграция 0019: Старокачаловская улица, дом 3, корпус 3

    def test_страницы_открываются(self):
        адреса = [reverse("shop:%s" % имя) for имя in (
            "home", "catalog", "search", "wishlist", "office", "about", "contacts",
            "delivery", "offer", "privacy", "terms", "cart", "login", "register")]
        адреса += [reverse("shop:collection", args=["women"]), self.платье.get_absolute_url()]
        for адрес in адреса:
            with self.subTest(адрес=адрес):
                self.assertEqual(self.client.get(адрес).status_code, 200)

    def test_фильтры_и_мусор_в_адресе(self):
        ответ = self.client.get(reverse("shop:catalog"), {
            "category": "dress", "size": "M", "price-min": "абв", "price-max": "9000",
            "sort": "нет-такой", "color": "нет-такого"})
        self.assertEqual(ответ.status_code, 200)
        self.assertEqual(ответ.context["total"], 0)  # цвета нет — и товаров нет

    def test_поиск_по_названию_и_артикулу(self):
        for запрос in ("платье", self.платье.article.lower()):
            with self.subTest(запрос=запрос):
                ответ = self.client.get(reverse("shop:search"), {"q": запрос})
                self.assertIn(self.платье, list(ответ.context["products"]))

    def test_черновик_не_виден(self):
        self.платье.is_published = False
        self.платье.save()
        self.assertEqual(self.client.get(self.платье.get_absolute_url()).status_code, 404)
        ответ = self.client.get(reverse("shop:catalog"))
        self.assertNotIn(self.платье, list(ответ.context["products"]))

    def test_состав_и_доставка_из_карточки(self):
        ответ = self.client.get(self.платье.get_absolute_url())
        self.assertContains(ответ, "Лён 100 %")
        первая_строка = ShopSettings.get().delivery_returns.splitlines()[0]
        self.assertContains(ответ, первая_строка)

    def test_название_товара_не_исполняется(self):
        self.платье.name = '<script>alert(1)</script>'
        self.платье.save()
        ответ = self.client.get(reverse("shop:catalog"))
        self.assertNotContains(ответ, "<script>alert(1)</script>")
        self.assertContains(ответ, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_политика_пускает_шрифты_и_карту(self):
        политика = self.client.get(reverse("shop:office")).headers["Content-Security-Policy"]
        self.assertIn("font-src 'self'", политика)
        self.assertIn("manifest-src 'self'", политика)
        # Яндекс Карта — фрейм; чужих скриптов и картинок страница не грузит
        self.assertIn("frame-src https://yandex.ru", политика)
        self.assertIn("script-src 'self'", политика)
        self.assertNotIn("openstreetmap", политика)
        self.assertNotIn("unsafe-inline", политика)

    def test_офис_адрес_и_яндекс_карта(self):
        офис = Store.objects.get()
        ответ = self.client.get(reverse("shop:office"))
        self.assertContains(ответ, "Старокачаловская улица, дом 3, корпус 3")
        self.assertContains(ответ, "<h1 class=\"display pagehead__title\">Офис</h1>", html=False)
        # Координаты в адресе карты — через точку и в порядке «долгота, широта»
        self.assertContains(ответ, "https://yandex.ru/map-widget/v1/?ll=37.581990%2C55.569014")
        self.assertContains(ответ, "pt=37.581990%2C55.569014%2Cpm2rdm")
        self.assertContains(ответ, офис.map_url.replace("&", "&amp;"))
        self.assertContains(ответ, офис.route_url.replace("&", "&amp;"))
        self.assertNotContains(ответ, "Магазин")
        # Старый адрес раздела ведёт на новый
        self.assertRedirects(self.client.get("/stores/"), reverse("shop:office"), status_code=301)

    def test_офис_в_шапке_подвале_и_контактах(self):
        главная = self.client.get(reverse("shop:home"))
        self.assertContains(главная, 'href="%s">Офис</a>' % reverse("shop:office"))
        self.assertNotContains(главная, ">Магазины<")
        self.assertNotContains(главная, "3 магазина")
        контакты = self.client.get(reverse("shop:contacts"))
        self.assertContains(контакты, "Старокачаловская улица, дом 3, корпус 3")
        self.assertNotContains(контакты, "Цветной бульвар")

    def test_без_офиса_страница_жива(self):
        Store.objects.all().delete()
        ответ = self.client.get(reverse("shop:office"))
        self.assertEqual(ответ.status_code, 200)
        self.assertNotContains(ответ, "<iframe")
        self.assertEqual(self.client.get(reverse("shop:contacts")).status_code, 200)

    def test_шаблоны_без_встроенных_стилей_и_обработчиков(self):
        # CSP их всё равно заблокирует, а вёрстка молча развалится
        запрещено = re.compile(r'\sstyle="|<style|\son[a-z]+="|javascript:', re.I)
        for путь in (settings.BASE_DIR / "templates").rglob("*.html"):
            with self.subTest(шаблон=путь.name):
                self.assertIsNone(запрещено.search(путь.read_text(encoding="utf-8")))

    def test_связки_собраны(self):
        try:
            call_command("build_assets", check=True, stdout=io.StringIO())
        except CommandError as ошибка:
            self.fail(str(ошибка))


@override_settings(**НАСТРОЙКИ)
class ПустойКаталогТест(TestCase):

    def test_кадр_и_факты_на_главной_без_товаров(self):
        # Каталог заводят с нуля: главная не должна терять кадр с вышивкой и факты
        ответ = self.client.get(reverse("shop:home"))
        self.assertContains(ответ, "Вышивка шёлковой нитью")
        self.assertContains(ответ, "brand-machine")
        self.assertContains(ответ, "320 г/м²")
        self.assertNotContains(ответ, "home-collection")


@override_settings(**НАСТРОЙКИ)
class ЗаставкаТест(TestCase):

    def test_ролик_при_каждом_заходе(self):
        # Вернулись на главную из каталога — заставка снова на месте
        for _ in range(2):
            ответ = self.client.get(reverse("shop:home"))
            self.assertContains(ответ, "page--intro")
            self.assertContains(ответ, "data-film-video")
            self.assertContains(ответ, "masthead--over")

    def test_заставку_можно_пропустить(self):
        ответ = self.client.get(reverse("shop:home"))
        # Кнопка скрыта до запуска ролика: без скрипта пропускать нечего
        self.assertRegex(ответ.content.decode(),
                         r'<button class="stage__skip" type="button" data-film-skip hidden>Пропустить')

    def test_видео_разрешено_защитой_сайта(self):
        ответ = self.client.get(reverse("shop:home"))
        self.assertIn("media-src 'self'", ответ["Content-Security-Policy"])


@override_settings(**НАСТРОЙКИ)
class РоликиКоллекцийТест(TestCase):

    def test_у_мужской_свой_ролик_и_баннер(self):
        ответ = self.client.get(reverse("shop:collection", args=["men"]))
        self.assertContains(ответ, "video/collections/men")
        self.assertContains(ответ, "banner-men")

    def test_ролик_идёт_один_раз_и_без_кнопки_паузы(self):
        # Как заставка на главной: проиграл и замер на последнем кадре.
        # С атрибутом loop он шёл бы по кругу, а кнопка паузы нужна только
        # движению дольше пяти секунд.
        for slug in ("new", "women", "men"):
            with self.subTest(коллекция=slug):
                html = self.client.get(reverse("shop:collection", args=[slug])).content.decode()
                тег = re.search(r"<video[^>]*data-banner-video[^>]*>", html)
                self.assertIsNotNone(тег, "у коллекции пропал ролик")
                self.assertNotRegex(тег.group(0), r"\bloop\b")
                self.assertNotIn("data-banner-pause", html)

    def test_без_ролика_остаётся_картинка(self):
        ответ = self.client.get(reverse("shop:collection", args=["kids"]))
        self.assertNotContains(ответ, "data-banner-video")
