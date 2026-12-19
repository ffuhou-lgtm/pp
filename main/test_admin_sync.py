# -*- coding: utf-8 -*-
"""
Панель управления → база → страница сайта, глазами заказчицы и покупателя.

    python manage.py test main

Каждая проверка идёт одним и тем же путём: заказчица (группа «Менеджер
каталога», не суперпользователь) делает действие в админке так, как его
отправил бы браузер; затем смотрим, что записалось в базу и что увидит
посетитель на сайте.
"""

import re

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.cache import cache
from django.forms import modelform_factory
from django.test import Client, TestCase, override_settings
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from .admin import СвежаяЗаписьForm
from .admin_site import ADMIN_CONFIRMED, ADMIN_IDLE
from .models import (Category, Collection, Color, DeliveryMethod, Order, Product, ProductPhoto,
                     ProductSize, ReturnRequest, ShopSettings, Store)
from .test_orders import товар as товар_без_фото
from .tests import НАСТРОЙКИ, картинка, менеджер_каталога, в_админку

ПАРОЛЬ = "Ласточка-на-проводе-2026"


def товар(**kwargs):
    """Опубликованный товар с фотографией: без неё панель при первом же
    сохранении карточки переводит товар в черновики — так и задумано."""
    product = товар_без_фото(**kwargs)
    ProductPhoto.objects.create(product=product, image=картинка())
    return product


def _положить(data, bound):
    value = bound.value()
    if value is None or value is False or value == "":
        return
    if isinstance(value, (list, tuple)):
        data[bound.html_name] = [str(item) for item in value]
    else:
        data[bound.html_name] = "on" if value is True else str(value)


def данные_формы(ответ, **правки):
    """То, что браузер отправил бы с открытой формы админки, плюс правки."""
    data = {}
    form = ответ.context["adminform"].form
    for name in form.fields:
        _положить(data, form[name])
    for inline in ответ.context["inline_admin_formsets"]:
        formset = inline.formset
        for name in formset.management_form.fields:
            _положить(data, formset.management_form[name])
        for row in formset.forms:
            for name in row.fields:
                _положить(data, row[name])
    for name, value in правки.items():
        if value is False:
            data.pop(name, None)       # снятая галочка в запрос не попадает
        else:
            data[name] = value
    data.setdefault("_save", "Сохранить")
    return data


def сохранить_список(client, url, правки, query=""):
    """Правка прямо в списке админки (list_editable): {код записи: {поле: значение}}."""
    formset = client.get(url + query).context["cl"].formset
    data = {"_save": "Сохранить"}
    for name in formset.management_form.fields:
        _положить(data, formset.management_form[name])
    for row in formset.forms:
        for name in row.fields:
            _положить(data, row[name])
        for name, value in правки.get(row.instance.pk, {}).items():
            if value is False:
                data.pop(row.add_prefix(name), None)
            else:
                data[row.add_prefix(name)] = value
    return client.post(url + query, data, follow=True)


def действие(client, url, name, *objects):
    return client.post(url, {"action": name, "_selected_action": [obj.pk for obj in objects]},
                       follow=True)


def ссылки(ответ, css_class):
    """Адреса всех ссылок с таким классом — как их получит браузер."""
    html = ответ.content.decode()
    найдено = re.findall(r'<a class="%s[^"]*"[^>]*?href="([^"]*)"' % re.escape(css_class),
                         html, flags=re.S)
    return [адрес.replace("&amp;", "&") for адрес in найдено]


class Основа(TestCase):
    """Три браузера: заказчица в панели, посетитель без входа и покупатель."""

    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.панель = Client()
        в_админку(self.панель, менеджер_каталога())
        self.сайт = Client()
        self.анна = User.objects.create_user("anna@example.ru", email="anna@example.ru",
                                             password=ПАРОЛЬ, first_name="Анна")
        self.покупатель = Client()
        self.покупатель.force_login(self.анна)

    def править(self, obj, **правки):
        """Открывает карточку записи в админке, меняет поля и сохраняет."""
        url = reverse("admin:main_%s_change" % obj._meta.model_name, args=[obj.pk])
        ответ = self.панель.post(url, данные_формы(self.панель.get(url), **правки))
        if ответ.status_code == 200:
            self.fail("Форма не сохранилась: %s" % ответ.context["adminform"].form.errors)
        self.assertEqual(ответ.status_code, 302)
        obj.refresh_from_db()
        return obj

    def заказать(self, product, quantity=1, size="M", **анкета):
        self.покупатель.post(reverse("shop:cart_add"),
                             {"slug": product.slug, "size": size, "quantity": quantity})
        страница = self.покупатель.get(reverse("shop:checkout"))
        data = {"checkout_token": страница.context["checkout_token"], "first_name": "Анна",
                "last_name": "", "phone": "+7 926 712 12 76", "email": "anna@example.ru",
                "delivery": DeliveryMethod.objects.get(name="Курьер по Москве").pk,
                "address": "Москва, Тверская, 1", "comment": "", "payment": "on_delivery", "offer": "on"}
        data.update(анкета)
        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.покупатель.post(reverse("shop:checkout"), data)
        self.assertEqual(ответ.status_code, 302, "заказ не оформился")
        return Order.objects.latest("id")

    def в_меню(self):
        """Коллекции меню сайта: {код: сколько товаров показывает счётчик}."""
        меню = self.сайт.get(reverse("shop:home")).context["menu_collections"]
        return {коллекция.slug: коллекция.total for коллекция in меню}


@override_settings(**НАСТРОЙКИ)
class КаталогИзПанелиТест(Основа):

    def новый_товар(self, **правки):
        data = {
            "collections": [Collection.objects.get(slug="new").pk,
                            Collection.objects.get(slug="women").pk],
            "category": Category.objects.get(slug="suit").pk,
            "name": "Костюм с бомбером", "description": "Плотный футер с начёсом.",
            "slug": "", "article": "", "size_grid": "women", "price": "8200", "old_price": "",
            "care": "92% хлопок\nСтирка при 30°", "delivery_returns": "", "color": "",
            "material": "Футер", "is_published": "on", "position": "0",
            "photos-TOTAL_FORMS": "0", "photos-INITIAL_FORMS": "0",
            "photos-MIN_NUM_FORMS": "0", "photos-MAX_NUM_FORMS": "1000",
            "videos-TOTAL_FORMS": "0", "videos-INITIAL_FORMS": "0",
            "videos-MIN_NUM_FORMS": "0", "videos-MAX_NUM_FORMS": "1000",
            "sizes-TOTAL_FORMS": "0", "sizes-INITIAL_FORMS": "0",
            "sizes-MIN_NUM_FORMS": "0", "sizes-MAX_NUM_FORMS": "1000",
            "_save": "Сохранить",
        }
        data.update(правки)
        return self.панель.post(reverse("admin:main_product_add"), data, follow=True)

    def test_товар_от_формы_до_витрины_и_обратно(self):
        ответ = self.новый_товар(new_photos=[картинка("a.jpg"), картинка("b.jpg")])
        self.assertEqual(ответ.status_code, 200)
        костюм = Product.objects.get(name="Костюм с бомбером")
        адрес = костюм.get_absolute_url()

        # В базе: опубликован, два фото, сетка размеров с нулевыми остатками
        self.assertTrue(костюм.is_published)
        self.assertEqual(костюм.photos.count(), 2)
        self.assertEqual(list(костюм.sizes.values_list("label", "stock")),
                         [("XS", 0), ("S", 0), ("M", 0), ("L", 0), ("XL", 0)])
        self.assertContains(ответ, "остаток 0")   # панель предупреждает про «нет в наличии»

        # На сайте: карточка есть, но купить нельзя — остатков нет
        страница = self.сайт.get(адрес)
        self.assertContains(страница, "Костюм с бомбером")
        self.assertContains(страница, "Нет в наличии")

        # Заказчица вписывает остатки в таблице размеров
        self.править(костюм, **{"sizes-2-stock": "4", "sizes-3-stock": "1"})
        self.assertEqual(ProductSize.objects.get(product=костюм, label="M").stock, 4)
        страница = self.сайт.get(адрес)
        self.assertContains(страница, "Добавить в корзину")
        self.assertContains(страница, "8200 ₽")
        self.assertContains(страница, "<li>92% хлопок</li>")
        self.assertContains(страница, "Плотный футер с начёсом.")
        self.assertContains(страница, костюм.article)

        # Товар виден во всех местах, куда его отнесли, и не виден в чужих
        for url in (reverse("shop:catalog"), reverse("shop:collection", args=["new"]),
                    reverse("shop:collection", args=["women"]), reverse("shop:home"),
                    reverse("shop:search") + "?q=бомбер"):
            with self.subTest(страница=url):
                self.assertContains(self.сайт.get(url), "Костюм с бомбером")
        # В «Мужское» товар не относили. Смотрим на саму выборку, а не на текст
        # страницы: в окне поиска в шапке есть блок «Выбирают сейчас» с товарами
        self.assertEqual(
            self.сайт.get(reverse("shop:collection", args=["men"])).context["total"], 0)
        self.assertContains(self.сайт.get("/sitemap.xml"), адрес)
        # Счётчик в меню считает только опубликованное
        self.assertEqual(self.в_меню()["women"], 1)

        # Скидка: новая цена и зачёркнутая старая — и в карточке, и в каталоге
        self.править(костюм, price="6900", old_price="8200", name="Костюм с бомбером, графит")
        страница = self.сайт.get(костюм.get_absolute_url())
        self.assertContains(страница, "Костюм с бомбером, графит")
        self.assertContains(страница, "6900")
        self.assertContains(страница, "8200 ₽</del>")
        self.assertContains(self.сайт.get(reverse("shop:catalog")), "<del>8200 ₽</del>6900 ₽")

        # Снять с публикации: товара нет нигде, по прямой ссылке — 404
        список = reverse("admin:main_product_changelist")
        действие(self.панель, список, "снять_с_публикации", костюм)
        self.assertEqual(self.сайт.get(костюм.get_absolute_url()).status_code, 404)
        self.assertNotContains(self.сайт.get(reverse("shop:catalog")), "Костюм с бомбером")
        self.assertNotContains(self.сайт.get("/sitemap.xml"), костюм.get_absolute_url())
        self.assertEqual(self.в_меню()["women"], 0)

        # И вернуть обратно
        действие(self.панель, список, "опубликовать", костюм)
        self.assertEqual(self.сайт.get(костюм.get_absolute_url()).status_code, 200)

    def test_недоделанный_товар_на_сайт_не_попадает(self):
        ответ = self.новый_товар()   # без фотографий
        self.assertContains(ответ, "сохранён как черновик")
        костюм = Product.objects.get(name="Костюм с бомбером")
        self.assertFalse(костюм.is_published)
        self.assertEqual(self.сайт.get(костюм.get_absolute_url()).status_code, 404)
        # Галочка «опубликован» прямо в списке товаров тоже не должна обойти проверку
        список = reverse("admin:main_product_changelist")
        сохранить_список(self.панель, список, {костюм.pk: {"is_published": "on"}})
        костюм.refresh_from_db()
        self.assertFalse(костюм.is_published, "товар без фото опубликовался из списка")
        self.assertEqual(self.сайт.get(костюм.get_absolute_url()).status_code, 404)

    def test_черновик_с_новыми_фото_публикуется_с_первого_сохранения(self):
        # Раньше проверка публикации смотрела на фото, загруженные до сохранения,
        # и товар оставался черновиком «без фотографий» до второй попытки
        self.новый_товар()
        костюм = Product.objects.get(name="Костюм с бомбером")
        url = reverse("admin:main_product_change", args=[костюм.pk])
        data = данные_формы(self.панель.get(url), is_published="on")
        data["new_photos"] = [картинка("a.jpg")]
        ответ = self.панель.post(url, data, follow=True)
        self.assertNotContains(ответ, "сохранён как черновик")
        костюм.refresh_from_db()
        self.assertTrue(костюм.is_published)
        self.assertEqual(self.сайт.get(костюм.get_absolute_url()).status_code, 200)

    def test_копия_публикуется_сразу_после_загрузки_фото(self):
        self.новый_товар(new_photos=[картинка("a.jpg")])
        костюм = Product.objects.get(name="Костюм с бомбером")
        действие(self.панель, reverse("admin:main_product_changelist"), "создать_копию", костюм)
        копия = Product.objects.get(name="Костюм с бомбером (копия)")
        url = reverse("admin:main_product_change", args=[копия.pk])
        data = данные_формы(self.панель.get(url), is_published="on", name="Костюм, графит")
        data["new_photos"] = [картинка("c.jpg")]
        self.панель.post(url, data)
        копия.refresh_from_db()
        self.assertTrue(копия.is_published)

    def test_товар_без_фото_и_размеров_сразу_уходит_с_сайта(self):
        # Обратная сторона той же ошибки: удалили все фото одним сохранением —
        # товар оставался опубликованным и стоял на сайте с заглушкой
        self.новый_товар(new_photos=[картинка("a.jpg")])
        костюм = Product.objects.get(name="Костюм с бомбером")
        self.assertTrue(костюм.is_published)
        url = reverse("admin:main_product_change", args=[костюм.pk])
        ответ = self.панель.post(
            url, данные_формы(self.панель.get(url), **{"photos-0-DELETE": "on"}), follow=True)
        self.assertContains(ответ, "сохранён как черновик")
        костюм.refresh_from_db()
        self.assertFalse(костюм.is_published)
        self.assertEqual(костюм.photos.count(), 0)
        self.assertEqual(self.сайт.get(костюм.get_absolute_url()).status_code, 404)

    def test_карточка_товара_не_затирает_остаток_от_заказа(self):
        # Карточка открыта, в это время пришёл заказ. Раньше «Сохранить»
        # записывало число, показанное при открытии, и заказ пропадал из остатков.
        платье = товар(name="Платье изо льна", price=5400, stock=10)
        url = reverse("admin:main_product_change", args=[платье.pk])

        def остаток():
            return ProductSize.objects.get(product=платье, label="M").stock

        вкладка = self.панель.get(url)                           # в поле остатка — 10
        self.заказать(платье, quantity=2)
        self.assertEqual(остаток(), 8)
        ответ = self.панель.post(
            url, данные_формы(вкладка, description="Новое описание"), follow=True)
        self.assertEqual(остаток(), 8)                           # а не 10
        self.assertNotContains(ответ, "пока карточка была открыта")
        self.assertContains(self.сайт.get(платье.get_absolute_url()), "Новое описание")

        # Привезли четыре штуки: в открытой карточке 8 исправили на 12, а тем
        # временем купили ещё одну. Прибавка применяется к свежему числу.
        вкладка = self.панель.get(url)
        self.заказать(платье, quantity=1)
        self.assertEqual(остаток(), 7)
        ответ = self.панель.post(url, данные_формы(вкладка, **{"sizes-0-stock": "12"}),
                                 follow=True)
        self.assertEqual(остаток(), 11)
        self.assertContains(ответ, "записано 11")

        # Обычная правка без помех записывается как есть
        self.править(платье, **{"sizes-0-stock": "3"})
        self.assertEqual(остаток(), 3)

    def test_двойное_сохранение_карточки_товара_не_удваивает_прибавку(self):
        # В карточке 10, вписали 15 и дважды нажали «Сохранить». Второй запрос
        # той же страницы раньше видел в базе уже 15 и прибавлял пять ещё раз.
        платье = товар(name="Платье изо льна", price=5400, stock=10)
        url = reverse("admin:main_product_change", args=[платье.pk])
        запрос = данные_формы(self.панель.get(url), **{"sizes-0-stock": "15"})
        self.assertIn("seen_version", запрос)
        self.assertEqual(self.панель.post(url, запрос).status_code, 302)
        ответ = self.панель.post(url, запрос)
        self.assertContains(ответ, "изменили после того, как вы открыли карточку")
        self.assertEqual(ProductSize.objects.get(product=платье, label="M").stock, 15)
        # Поле версии есть в самой странице, иначе браузер его не пришлёт
        self.assertRegex(self.панель.get(url).content.decode(),
                         r'<input type="hidden" name="seen_version" value="\d{4}-')

    def test_смотреть_на_сайте_только_у_опубликованного(self):
        self.новый_товар(new_photos=[картинка("a.jpg")])
        костюм = Product.objects.get(name="Костюм с бомбером")
        url = reverse("admin:main_product_change", args=[костюм.pk])
        страница = self.панель.get(url)
        self.assertContains(страница, 'class="viewsitelink"')
        self.assertContains(страница, костюм.get_absolute_url())
        действие(self.панель, reverse("admin:main_product_changelist"),
                 "снять_с_публикации", костюм)
        # У черновика кнопка вела бы на «страница не найдена»
        self.assertNotContains(self.панель.get(url), 'class="viewsitelink"')

    def test_порядок_фото_задаёт_обложку(self):
        self.новый_товар(new_photos=[картинка("a.jpg"), картинка("b.jpg")])
        костюм = Product.objects.get(name="Костюм с бомбером")
        первое, второе = костюм.photos.all()
        self.assertEqual(костюм.cover, первое)
        self.править(костюм, **{"photos-0-position": "2", "photos-1-position": "1",
                                "photos-1-alt": "Костюм со спины"})
        костюм = Product.objects.get(pk=костюм.pk)
        self.assertEqual(костюм.cover, второе)
        self.assertContains(self.сайт.get(костюм.get_absolute_url()), "Костюм со спины")

    def test_копия_товара_остаётся_черновиком(self):
        self.новый_товар(new_photos=[картинка("a.jpg")])
        костюм = Product.objects.get(name="Костюм с бомбером")
        действие(self.панель, reverse("admin:main_product_changelist"), "создать_копию", костюм)
        копия = Product.objects.get(name="Костюм с бомбером (копия)")
        self.assertFalse(копия.is_published)
        self.assertEqual(self.сайт.get(копия.get_absolute_url()).status_code, 404)
        self.assertEqual(self.сайт.get(reverse("shop:catalog")).context["total"], 1)

    def test_коллекция_категория_и_цвет(self):
        платье = товар(name="Платье изо льна", price=5400, stock=2)
        женское = Collection.objects.get(slug="women")
        платье.collections.add(женское)

        self.править(женское, title="Женская линия", eyebrow="Весна — лето")
        страница = self.сайт.get(reverse("shop:collection", args=["women"]))
        self.assertContains(страница, "Женская линия")
        self.assertContains(страница, "Весна — лето")

        self.править(платье.category, name="Платья и сарафаны")
        self.assertContains(self.сайт.get(reverse("shop:catalog")), "Платья и сарафаны")

        # Цвет: заказчица заводит его и назначает товару — появляется фильтр
        self.панель.post(reverse("admin:main_color_add"),
                         {"name": "Графит", "slug": "", "hex": "#3a3d42", "position": "1",
                          "_save": "Сохранить"})
        графит = Color.objects.get(name="Графит")
        self.править(платье, color=str(графит.pk))
        каталог = self.сайт.get(reverse("shop:catalog"))
        self.assertContains(каталог, "Графит")
        self.assertEqual(self.сайт.get(reverse("shop:catalog") + "?color=" + графит.slug)
                         .context["total"], 1)

    def test_баннер_из_панели_виден_а_не_закрыт_роликом(self):
        # У «Женского» есть ролик, снятый под её родной баннер. Раньше он шёл
        # поверх любой картинки, и выбранный в панели баннер был не виден.
        адрес = reverse("shop:collection", args=["women"])
        страница = self.сайт.get(адрес)
        self.assertContains(страница, "data-banner-video")
        self.assertContains(страница, "banner-women")

        self.править(Collection.objects.get(slug="women"), banner="banners/banner-field")
        страница = self.сайт.get(адрес)
        self.assertContains(страница, "banner-field")
        self.assertNotContains(страница, "data-banner-video")

        # Вернули родной баннер — ролик снова идёт
        self.править(Collection.objects.get(slug="women"), banner="banners/banner-women")
        self.assertContains(self.сайт.get(адрес), "data-banner-video")


@override_settings(**НАСТРОЙКИ)
class МенюИзПанелиТест(Основа):
    """Меню и подвал — из раздела «Коллекции», а не из вписанных в шаблон ссылок."""

    def setUp(self):
        super().setUp()
        self.коллекции = reverse("admin:main_collection_changelist")

    def пункты(self):
        главная = self.сайт.get(reverse("shop:home"))
        return ссылки(главная, "mainnav__link"), ссылки(главная, "colophon__link"), главная

    def test_меню_повторяет_коллекции_из_панели(self):
        меню, подвал, главная = self.пункты()
        адреса = ["/c/%s/" % код for код in ("new", "women", "men", "kids", "sale")]
        self.assertEqual(меню[:5], адреса)
        self.assertEqual(подвал[:5], адреса)
        # Скрыли все коллекции — путь в каталог из меню и подвала остаётся
        self.assertEqual((меню[5], подвал[5]), ("/catalog/", "/catalog/"))
        Collection.objects.update(show_in_menu=False)
        меню, подвал, _ = self.пункты()
        self.assertEqual((меню[0], подвал[0]), ("/catalog/", "/catalog/"))
        Collection.objects.update(show_in_menu=True)
        # Подписи — названия коллекций, как их видит заказчица
        for название in ("Новинки", "Женское", "Мужское", "Детское", "Распродажа"):
            self.assertContains(главная, ">%s<span class=\"mainnav__count\">" % название)

    def test_галочка_порядок_и_название_работают(self):
        детское = Collection.objects.get(slug="kids")
        распродажа = Collection.objects.get(slug="sale")
        сохранить_список(self.панель, self.коллекции, {
            детское.pk: {"show_in_menu": False},
            распродажа.pk: {"position": "1"},
        })
        меню, подвал, _ = self.пункты()
        self.assertEqual(меню[:4], ["/c/sale/", "/c/new/", "/c/women/", "/c/men/"])
        self.assertNotIn("/c/kids/", меню + подвал)
        # Скрытая из меню коллекция по прямой ссылке открывается
        self.assertEqual(self.сайт.get("/c/kids/").status_code, 200)

        self.править(распродажа, name="Скидки сезона")
        _, _, главная = self.пункты()
        self.assertContains(главная, ">Скидки сезона<span class=\"mainnav__count\">")
        self.assertContains(главная, 'href="/c/sale/">Скидки сезона</a>')
        self.assertNotContains(главная, ">Распродажа<")

    def test_новая_коллекция_сама_появляется_в_меню(self):
        self.панель.post(reverse("admin:main_collection_add"), {
            "name": "Аксессуары", "slug": "", "position": "5", "show_in_menu": "on",
            "title": "", "eyebrow": "", "banner": "", "_save": "Сохранить"})
        аксессуары = Collection.objects.get(name="Аксессуары")
        шарф = товар(name="Шарф", price=1900, stock=3)
        шарф.collections.add(аксессуары)

        меню, подвал, главная = self.пункты()
        self.assertEqual(меню[0], аксессуары.get_absolute_url())
        self.assertIn(аксессуары.get_absolute_url(), подвал)
        self.assertContains(главная, ">Аксессуары<span class=\"mainnav__count\">1</span>")
        страница = self.сайт.get(аксессуары.get_absolute_url())
        self.assertEqual(страница.context["total"], 1)

    def test_код_коллекции_после_создания_не_меняется(self):
        # Код — это адрес страницы: по нему собраны блоки главной и ролики
        женское = Collection.objects.get(slug="women")
        url = reverse("admin:main_collection_change", args=[женское.pk])
        data = данные_формы(self.панель.get(url), name="Женская коллекция")
        data["slug"] = "zhenskoe"        # подделанный запрос: поля в форме нет
        self.панель.post(url, data)
        женское.refresh_from_db()
        self.assertEqual((женское.slug, женское.name), ("women", "Женская коллекция"))
        self.assertEqual(self.сайт.get("/c/women/").status_code, 200)


@override_settings(**НАСТРОЙКИ)
class ВитринаФильтрыТест(Основа):

    def setUp(self):
        super().setUp()
        self.платье = товар(name="Платье изо льна", price=5400, stock=2)
        self.платье.collections.add(Collection.objects.get(slug="women"))
        self.рубашка = Product.objects.create(
            name="Рубашка в клетку", category=Category.objects.get(slug="shirt"),
            price=3900, is_published=True)
        ProductSize.objects.create(product=self.рубашка, label="L", stock=4)
        ProductPhoto.objects.create(product=self.рубашка, image=картинка())
        self.рубашка.collections.add(Collection.objects.get(slug="men"))

    def test_сортировка_и_разделы_не_сбрасывают_фильтры(self):
        ответ = self.сайт.get(reverse("shop:catalog") + "?size=M&price-max=6000")
        self.assertEqual(ответ.context["total"], 1)
        сортировка = ссылки(ответ, "dropdown__item")
        разделы = ссылки(ответ, "toolbar__tag")
        self.assertEqual(len(сортировка), len(ответ.context["sorts"]))
        for адрес in сортировка + разделы:
            with self.subTest(адрес=адрес):
                self.assertIn("size=M", адрес)
                self.assertIn("price-max=6000", адрес)
        # Переход по ссылке сортировки оставляет ту же выборку
        дешёвые = next(адрес for адрес in сортировка if "sort=cheap" in адрес)
        ответ = self.сайт.get(reverse("shop:catalog") + дешёвые)
        self.assertEqual(ответ.context["total"], 1)
        self.assertEqual(ответ.context["active_sort"], "cheap")
        # «Всё» снимает только раздел, фильтры остаются
        ответ = self.сайт.get(reverse("shop:catalog") + "?category=dress&size=M")
        всё = ссылки(ответ, "toolbar__tag")[0]
        self.assertNotIn("category=", всё)
        self.assertIn("size=M", всё)

    def test_разделы_только_те_что_есть_в_коллекции(self):
        def разделы(адрес):
            return [раздел.slug for раздел in self.сайт.get(адрес).context["categories"]]

        self.assertEqual(разделы(reverse("shop:collection", args=["women"])), ["dress"])
        self.assertEqual(разделы(reverse("shop:collection", args=["men"])), ["shirt"])
        self.assertEqual(set(разделы(reverse("shop:catalog"))), {"dress", "shirt"})
        # Раздел не пропадает из ярлыков оттого, что его выбрали или наложили фильтр
        self.assertEqual(
            разделы(reverse("shop:collection", args=["women"]) + "?category=dress&size=XL"),
            ["dress"])
        # Раздел с одними черновиками в ярлыки не попадает
        Product.objects.filter(pk=self.рубашка.pk).update(is_published=False)
        self.assertEqual(разделы(reverse("shop:catalog")), ["dress"])

    def test_сбросить_всё_на_поиске_оставляет_на_поиске(self):
        ответ = self.сайт.get(reverse("shop:search") + "?q=платье&size=M")
        html = ответ.content.decode()
        адрес = re.search(r'<a class="link-action" href="([^"]*)">Сбросить всё</a>', html).group(1)
        self.assertTrue(адрес.startswith("?"), адрес)
        self.assertNotIn("size=", адрес)
        self.assertIn("q=", адрес)


@override_settings(**НАСТРОЙКИ)
class ДоставкаНастройкиОфисТест(Основа):

    def test_цены_доставки_из_списка_доходят_до_оформления(self):
        курьер = DeliveryMethod.objects.get(name="Курьер по Москве")
        россия = DeliveryMethod.objects.get(name="Доставка по России")
        сохранить_список(self.панель, reverse("admin:main_deliverymethod_changelist"), {
            курьер.pk: {"price": "490", "free_from": "10000"},
            россия.pk: {"is_active": False},
        })
        курьер.refresh_from_db()
        self.assertEqual((курьер.price, курьер.free_from), (490, 10000))

        страница = self.сайт.get(reverse("shop:delivery"))
        self.assertContains(страница, "490 ₽")
        self.assertContains(страница, "бесплатно от 10000 ₽")
        self.assertNotContains(страница, "Доставка по России")

        платье = товар(price=5400, stock=3)
        order = self.заказать(платье, delivery=курьер.pk)
        self.assertEqual(order.shipping, 490)
        self.assertEqual(order.total, 5400 + 490)
        оформление = self.покупатель.get(reverse("shop:checkout"))
        self.assertEqual(оформление.status_code, 302)          # корзина уже пуста
        # Выключенный способ в оформлении не принять даже подделанным запросом
        self.покупатель.post(reverse("shop:cart_add"), {"slug": платье.slug, "size": "M"})
        токен = self.покупатель.get(reverse("shop:checkout")).context["checkout_token"]
        ответ = self.покупатель.post(reverse("shop:checkout"), {
            "checkout_token": токен, "first_name": "Анна", "phone": "+7 926 712 12 76",
            "delivery": россия.pk, "address": "Казань", "payment": "on_delivery", "offer": "on"})
        self.assertContains(ответ, "Выберите способ доставки из списка")

    def test_бесплатная_доставка_от_суммы(self):
        курьер = DeliveryMethod.objects.get(name="Курьер по Москве")
        сохранить_список(self.панель, reverse("admin:main_deliverymethod_changelist"),
                         {курьер.pk: {"free_from": "5000"}})
        order = self.заказать(товар(price=5400, stock=3), delivery=курьер.pk)
        self.assertEqual((order.shipping, order.total), (0, 5400))

    def test_настройки_магазина_видны_на_сайте(self):
        self.править(ShopSettings.get(), return_days="21",
                     delivery_returns="Курьер по Москве — 490 ₽.\nНа возврат три недели.",
                     orders_email="shop@example.ru")
        self.assertEqual(ShopSettings.get().return_days, 21)

        # Срок возврата один — в настройках; страницы магазина берут его оттуда.
        # Оферта — договор, согласованный с банком, в ней срок свой (test_payment_page)
        self.assertContains(self.сайт.get(reverse("shop:delivery")), "в течение 21")
        главная = self.сайт.get(reverse("shop:home"))
        self.assertContains(главная, '<span class="facts__value">21 день</span>')
        self.assertNotContains(главная, "14 дней")

        платье = товар(price=5400, stock=1)
        карточка = self.сайт.get(платье.get_absolute_url())
        self.assertContains(карточка, "Курьер по Москве — 490 ₽.")
        self.assertContains(карточка, "На возврат три недели.")
        # Свой текст у товара важнее общего
        self.править(платье, delivery_returns="Только самовывоз.")
        карточка = self.сайт.get(платье.get_absolute_url())
        self.assertContains(карточка, "Только самовывоз.")
        self.assertNotContains(карточка, "На возврат три недели.")
        # Главная панели больше не предупреждает про почту
        self.assertNotContains(self.панель.get(reverse("admin:index")), "никуда не уходят")

    def test_срок_возврата_не_короче_законного(self):
        настройки = ShopSettings.get()
        url = reverse("admin:main_shopsettings_change", args=[настройки.pk])
        ответ = self.панель.post(url, данные_формы(self.панель.get(url), return_days="3"))
        self.assertContains(ответ, "Не меньше 7 дней")
        self.assertEqual(ShopSettings.get().return_days, 14)
        self.править(настройки, return_days="7")
        self.assertContains(self.сайт.get(reverse("shop:delivery")), "в течение 7")

    def test_сайт_обещает_только_ту_оплату_что_есть_на_оформлении(self):
        # Оферта не в счёт: это договор, согласованный с банком, он перечисляет
        # все способы, а выбирать покупатель может из тех, что предложены (п. 3.9)
        доставка = self.сайт.get(reverse("shop:delivery"))
        self.assertContains(доставка, "При получении — наличными или картой")
        for обещание in ("СБП", "Системе быстрых платежей", "Системы быстрых платежей",
                         "картой на сайте", "Подели", "Сплит", "Долями"):
            self.assertNotContains(доставка, обещание)
        # А на оформлении — ровно эти два способа
        платье = товар(price=5400, stock=1)
        self.покупатель.post(reverse("shop:cart_add"), {"slug": платье.slug, "size": "M"})
        оформление = self.покупатель.get(reverse("shop:checkout"))
        self.assertEqual(re.findall(r'name="payment" value="(\w+)"', оформление.content.decode()),
                         ["on_delivery", "invoice"])

    def test_офис_из_панели_на_странице_в_контактах_и_в_оформлении(self):
        офис = Store.objects.get()
        self.править(офис, name="Офис и шоурум", address="Москва, Тверская улица, 7",
                     metro="Охотный Ряд", hours="Пн–Пт 11:00–20:00",
                     note="Вход со двора, домофон 12.", latitude="55.757800", longitude="37.611500")

        страница = self.сайт.get(reverse("shop:office"))
        for фраза in ("Офис и шоурум", "Москва, Тверская улица, 7", "Метро Охотный Ряд",
                      "Пн–Пт 11:00–20:00", "Вход со двора, домофон 12."):
            self.assertContains(страница, фраза)
        self.assertContains(страница, "ll=37.611500%2C55.757800")
        self.assertNotContains(страница, "Старокачаловская")

        контакты = self.сайт.get(reverse("shop:contacts"))
        self.assertContains(контакты, "Москва, Тверская улица, 7")
        self.assertContains(контакты, "Пн–Пт 11:00–20:00")

        платье = товар(price=5400, stock=2)
        self.покупатель.post(reverse("shop:cart_add"), {"slug": платье.slug, "size": "M"})
        оформление = self.покупатель.get(reverse("shop:checkout"))
        self.assertContains(оформление, "Москва, Тверская улица, 7")
        order = self.заказать(платье, delivery=DeliveryMethod.objects.get(kind="pickup").pk,
                              address="")
        self.assertEqual(order.store, офис)
        готово = self.покупатель.get(reverse("shop:checkout_done", args=[order.public_id]))
        self.assertContains(готово, "Офис и шоурум, Москва, Тверская улица, 7")


@override_settings(**НАСТРОЙКИ)
class ЗаказыИВозвратыТест(Основа):

    def setUp(self):
        super().setUp()
        настройки = ShopSettings.get()
        настройки.orders_email = "shop@example.ru"
        настройки.save()
        self.платье = товар(price=3000, stock=5)
        self.заказы = reverse("admin:main_order_changelist")

    def кабинет(self):
        return self.покупатель.get(reverse("shop:account_orders"))

    def остаток(self):
        return ProductSize.objects.get(product=self.платье, label="M").stock

    def вернуть_деньги(self, заявка, сумма=None):
        """«Деньги возвращены» — вместе с записью в журнале возвратов, как требует панель.

        Право записывать возвраты — отдельное, у «Менеджера каталога» его нет:
        выдаём его сотруднику, как сделал бы суперпользователь.
        """
        сотрудник = User.objects.get(pk=self.панель.session["_auth_user_id"])
        сотрудник.user_permissions.add(*Permission.objects.filter(
            codename__in=("add_refund", "view_refund")))
        заявка.order.mark_paid()                       # покупатель заплатил при получении
        url = reverse("admin:main_returnrequest_change", args=[заявка.pk])
        data = данные_формы(self.панель.get(url), status="refunded")
        n = int(data["refunds-TOTAL_FORMS"])
        data.update({"refunds-TOTAL_FORMS": str(n + 1),
                     "refunds-%d-amount" % n: str(сумма or заявка.amount),
                     "refunds-%d-method" % n: "transfer"})
        ответ = self.панель.post(url, data)
        if ответ.status_code == 200:
            self.fail("Форма не сохранилась: %s %s" % (
                ответ.context["adminform"].form.errors,
                [f.errors for f in ответ.context["inline_admin_formsets"]]))
        заявка.refresh_from_db()
        return заявка

    def заявка_на_возврат(self, order, quantity=1):
        позиция = order.items.get()
        with self.captureOnCommitCallbacks(execute=True):
            self.покупатель.post(reverse("shop:account_return_new", args=[order.pk]),
                                 {"item-%d" % позиция.pk: quantity, "reason": "Не подошёл размер",
                                  "refund_details": "СБП: +7 926 712 12 76, Т-Банк"})
        return ReturnRequest.objects.latest("id")

    def test_заказ_виден_в_панели_а_статусы_в_кабинете(self):
        order = self.заказать(self.платье, quantity=2)
        self.assertEqual(self.остаток(), 3)
        self.assertEqual({tuple(m.to) for m in mail.outbox},
                         {("anna@example.ru",), ("shop@example.ru",)})

        # Панель: счётчик новых заказов, сам заказ в списке и в карточке
        главная = self.панель.get(reverse("admin:index"))
        self.assertContains(главная, "<b>1</b> новых заказов")
        self.assertContains(self.панель.get(self.заказы + "?status__exact=new"), order.number)
        карточка = self.панель.get(reverse("admin:main_order_change", args=[order.pk]))
        self.assertContains(карточка, "Москва, Тверская, 1")
        self.assertContains(карточка, "Платье изо льна")
        self.assertContains(self.кабинет(), "Новый")

        for действие_, статус in (("подтвердить", "Подтверждён"), ("отправить", "Отправлен"),
                                  ("выполнить", "Выполнен")):
            with self.subTest(статус=статус):
                действие(self.панель, self.заказы, действие_, order)
                self.assertContains(self.кабинет(), статус)
        order.refresh_from_db()
        self.assertIsNotNone(order.done_at)

        # Состояние оплаты покупатель видит в кабинете — так обещает оферта
        self.assertContains(self.кабинет(), "При получении — ожидает оплаты")
        действие(self.панель, self.заказы, "отметить_оплату", order)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)
        self.assertIsNotNone(order.paid_at)
        self.assertContains(self.кабинет(), "При получении — оплачен")
        self.assertContains(self.панель.get(reverse("admin:index")), "<b>0</b> новых заказов")

    def test_оплата_в_карточке_ставит_дату(self):
        # Раньше дату ставило только действие в списке, а в карточке «Оплачен»
        # оставался без даты
        order = self.заказать(self.платье)
        self.править(order, payment_status="paid")
        self.assertIsNotNone(order.paid_at)
        self.править(order, payment_status="pending")
        self.assertIsNone(order.paid_at)
        # «Возвращён» руками не ставится — его ставит журнал возвратов денег
        # (test_refunds); дата оплаты при возврате остаётся
        url = reverse("admin:main_order_change", args=[order.pk])
        ответ = self.панель.post(url, данные_формы(self.панель.get(url), payment_status="refunded"))
        self.assertContains(ответ, "ставится сам")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.PENDING)

    def test_отмена_в_карточке_возвращает_остаток_и_окончательна(self):
        order = self.заказать(self.платье, quantity=2)
        действие(self.панель, self.заказы, "отметить_оплату", order)
        url = reverse("admin:main_order_change", args=[order.pk])
        ответ = self.панель.post(url, данные_формы(self.панель.get(url), status="cancelled"),
                                 follow=True)
        self.assertContains(ответ, "верните деньги покупателю")
        self.assertEqual(self.остаток(), 5)
        self.assertContains(self.кабинет(), "Отменён")
        # Отменённый оплаченный заказ: покупатель видит, что деньги за ним
        self.assertContains(self.кабинет(), "При получении — оплачен")
        self.assertContains(self.сайт.get(self.платье.get_absolute_url()), "Добавить в корзину")

        # Вернуть в работу нельзя ни действием, ни формой — и без ошибки 500
        действие(self.панель, self.заказы, "подтвердить", order)
        ответ = self.панель.post(url, данные_формы(self.панель.get(url), status="new"))
        self.assertIn(ответ.status_code, (200, 302))
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(self.остаток(), 5)

    def test_карточка_открытая_до_изменений_не_затирает_их(self):
        # Карточку открыли, потом заказ оплатили и выполнили действиями в
        # списке. Раньше сохранение старой вкладки молча возвращало «Новый» и
        # «Ожидает оплаты» и стирало дату оплаты.
        order = self.заказать(self.платье, quantity=2)
        url = reverse("admin:main_order_change", args=[order.pk])
        вкладка = данные_формы(self.панель.get(url), comment="Позвонить за час")

        действие(self.панель, self.заказы, "отметить_оплату", order)
        действие(self.панель, self.заказы, "выполнить", order)

        ответ = self.панель.post(url, вкладка)
        self.assertContains(ответ, "изменили после того, как вы открыли карточку")
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_status, order.comment),
                         (Order.Status.DONE, Order.PaymentStatus.PAID, ""))
        self.assertIsNotNone(order.paid_at)
        # Повторная отправка той же страницы (F5) отклоняется так же
        self.assertEqual(self.панель.post(url, вкладка).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.comment, "")
        # А заново открытая карточка сохраняется
        self.править(order, comment="Позвонить за час")
        self.assertEqual((order.status, order.comment), (Order.Status.DONE, "Позвонить за час"))

    def test_скрытые_поля_версии_есть_в_самой_странице(self):
        # Остальные тесты собирают запрос из полей формы. Здесь проверяем, что
        # поля дошли до разметки: без них браузер не прислал бы версию, и
        # панель отклоняла бы каждое сохранение.
        order = self.заказать(self.платье, quantity=2)
        действие(self.панель, self.заказы, "выполнить", order)
        заявка = self.заявка_на_возврат(order)
        for адрес in (reverse("admin:main_order_change", args=[order.pk]),
                      reverse("admin:main_returnrequest_change", args=[заявка.pk])):
            with self.subTest(адрес=адрес):
                html = self.панель.get(адрес).content.decode()
                поле = re.search(r'<input type="hidden" name="seen_version" value="([^"]+)"', html)
                self.assertIsNotNone(поле, "поля версии нет в разметке карточки")
                self.assertRegex(поле.group(1), r"^\d{4}-\d\d-\d\dT")
        html = self.панель.get(
            reverse("admin:main_product_change", args=[self.платье.pk])).content.decode()
        self.assertRegex(html, r'<input type="hidden" name="sizes-0-shown_stock" value="3"')
        # Запрос «как из браузера»: только то, что есть в разметке карточки заказа
        url = reverse("admin:main_order_change", args=[order.pk])
        html = self.панель.get(url).content.decode()
        версия = re.search(r'name="seen_version" value="([^"]+)"', html).group(1)
        ответ = self.панель.post(url, {
            "status": "done", "first_name": "Анна", "last_name": "", "phone": "+7 926 712 12 76",
            "email": "anna@example.ru", "address": "Москва, Тверская, 1", "comment": "Из браузера",
            "payment_status": "pending", "payment_reference": "", "seen_version": версия,
            "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "1", "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "0", "items-0-id": str(order.items.get().pk),
            "items-0-order": str(order.pk), "attempts-TOTAL_FORMS": "0",
            "attempts-INITIAL_FORMS": "0", "attempts-MIN_NUM_FORMS": "0",
            "attempts-MAX_NUM_FORMS": "0", "_save": "Сохранить"})
        self.assertEqual(ответ.status_code, 302, "карточка заказа не сохранилась")
        order.refresh_from_db()
        self.assertEqual(order.comment, "Из браузера")

    def test_двойное_сохранение_не_возвращает_вещи_дважды(self):
        # Двойной щелчок по «Сохранить»: оба запроса несут одну и ту же версию
        # записи. Первый отменяет заказ; второй раньше записывал свою
        # устаревшую копию целиком, сбрасывал отметку «вещи возвращены», и
        # склад рос второй раз.
        order = self.заказать(self.платье, quantity=2)
        Форма = modelform_factory(Order, form=СвежаяЗаписьForm, fields=["status"])
        запрос = {"status": "cancelled",
                  "seen_version": СвежаяЗаписьForm.version_of(order.updated_at)}

        первый = Форма(dict(запрос), instance=Order.objects.get(pk=order.pk))
        второй_читает = Order.objects.get(pk=order.pk)        # до сохранения первого
        self.assertTrue(первый.is_valid())
        первый.save()
        self.assertEqual(self.остаток(), 5)

        второй = Форма(dict(запрос), instance=второй_читает)
        self.assertFalse(второй.is_valid())
        self.assertIn("изменили после того", " ".join(второй.non_field_errors()))
        self.assertEqual(self.остаток(), 5)
        # Без поля версии (подделанный запрос) форма тоже не сохраняет
        self.assertFalse(Форма({"status": "new"}, instance=Order.objects.get(pk=order.pk)).is_valid())

    def test_действие_в_списке_не_оживляет_отменённый_заказ(self):
        order = self.заказать(self.платье)
        self.править(order, status="cancelled")
        # У отменённого неоплаченного заказа «ожидает оплаты» читалось бы как долг
        кабинет = self.кабинет()
        self.assertContains(кабинет, "При получении</dd>")
        self.assertNotContains(кабинет, "ожидает оплаты")
        for имя in ("подтвердить", "отправить", "выполнить"):
            действие(self.панель, self.заказы, имя, order)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(self.остаток(), 5)

    def test_правка_контактов_в_заказе_не_трогает_состав(self):
        order = self.заказать(self.платье)
        self.править(order, phone="+7 999 111 22 33", comment="Позвонить за час")
        self.assertEqual(order.phone, "+7 999 111 22 33")
        self.assertEqual((order.total, order.items.get().price), (3350, 3000))
        # Цена в каталоге выросла — в заказе остаётся та, на которую человек согласился
        self.править(self.платье, price="4000", name="Платье изо льна, новое")
        позиция = order.items.get()
        self.assertEqual((позиция.price, позиция.product_name), (3000, "Платье изо льна"))
        # В кабинете — прежняя сумма заказа: 3000 ₽ за вещь и 350 ₽ доставка
        кабинет = self.кабинет()
        self.assertContains(кабинет, "3350 ₽")
        self.assertNotContains(кабинет, "4350 ₽")
        # А на витрине цена уже новая
        self.assertContains(self.сайт.get(self.платье.get_absolute_url()), "4000 ₽")

    def test_возврат_от_заявки_до_склада(self):
        order = self.заказать(self.платье, quantity=2)
        действие(self.панель, self.заказы, "выполнить", order)
        self.assertEqual(self.остаток(), 3)

        заявка = self.заявка_на_возврат(order)
        self.assertContains(self.панель.get(reverse("admin:index")), "<b>1</b> заявок на возврат")
        self.assertEqual(mail.outbox[-1].to, ["shop@example.ru"])
        # В карточке заявки — сколько денег вернуть
        карточка = self.панель.get(reverse("admin:main_returnrequest_change", args=[заявка.pk]))
        self.assertContains(карточка, "3000 ₽")

        self.править(заявка, status="approved", answer="Привезите вещь в офис.")
        страница = self.покупатель.get(reverse("shop:account_returns"))
        self.assertContains(страница, "Одобрена")
        self.assertContains(страница, "Привезите вещь в офис.")
        self.assertEqual(self.остаток(), 3)            # вещь ещё у покупателя

        self.править(заявка, status="received")
        self.assertEqual(self.остаток(), 4)            # приехала — снова в продаже
        self.вернуть_деньги(заявка)
        self.assertEqual(self.остаток(), 4)            # второй раз склад не растёт
        self.assertContains(self.покупатель.get(reverse("shop:account_returns")),
                            "Деньги возвращены")
        # «Деньги возвращены» — последний статус: поле в карточке закрыто, и
        # подделанный запрос его не меняет
        url = reverse("admin:main_returnrequest_change", args=[заявка.pk])
        data = данные_формы(self.панель.get(url))
        self.assertNotIn("status", data)
        self.панель.post(url, dict(data, status="declined"))
        заявка.refresh_from_db()
        self.assertEqual(заявка.status, ReturnRequest.Status.REFUNDED)
        self.assertEqual(self.остаток(), 4)
        # Создать заявку из панели нельзя: её оформляет покупатель
        self.assertEqual(self.панель.get(reverse("admin:main_returnrequest_add")).status_code, 403)

    def test_отказ_после_получения_снимает_вещь_со_склада(self):
        # Вещь приняли, осмотрели, отказали и отправили обратно покупателю.
        # Раньше она оставалась в остатках, и сайт продавал то, чего нет.
        order = self.заказать(self.платье, quantity=2)            # 5 → 3
        действие(self.панель, self.заказы, "выполнить", order)
        заявка = self.заявка_на_возврат(order)
        self.править(заявка, status="received")
        self.assertEqual(self.остаток(), 4)
        self.править(заявка, status="declined", answer="Вещь со следами носки.")
        self.assertEqual(self.остаток(), 3)
        self.править(заявка, answer="Вещь со следами носки. Отправили обратно.")
        self.assertEqual(self.остаток(), 3)                        # повторно не снимаем
        # «Отказ» окончательный: поля статуса в карточке нет, подделанный запрос не проходит
        url = reverse("admin:main_returnrequest_change", args=[заявка.pk])
        data = данные_формы(self.панель.get(url))
        self.assertNotIn("status", data)
        self.панель.post(url, dict(data, status="received"))
        заявка.refresh_from_db()
        self.assertEqual(заявка.status, ReturnRequest.Status.DECLINED)
        заявка.status = ReturnRequest.Status.RECEIVED
        with self.assertRaises(ValueError):
            заявка.save()
        self.assertEqual(self.остаток(), 3)
        # Отметку «получена» поставили по ошибке и вернули заявку назад
        вторая = self.заявка_на_возврат(order)
        self.assertNotEqual(вторая.pk, заявка.pk)                  # после отказа можно подать снова
        self.править(вторая, status="received")
        self.assertEqual(self.остаток(), 4)
        self.править(вторая, status="approved")
        self.assertEqual(self.остаток(), 3)
        self.вернуть_деньги(вторая)
        self.assertEqual(self.остаток(), 4)

    def test_отмена_заказа_после_принятого_возврата_не_удваивает_склад(self):
        order = self.заказать(self.платье, quantity=2)            # 5 → 3
        действие(self.панель, self.заказы, "отправить", order)
        заявка = self.заявка_на_возврат(order)                    # по отправленному можно
        self.править(заявка, status="received")
        self.assertEqual(self.остаток(), 4)
        # Заказ закрывают отменой: возвращается только то, что ещё не вернулось
        self.править(order, status="cancelled")
        self.assertEqual(self.остаток(), 5)

    def test_заявка_после_отмены_заказа_остатки_уже_не_двигает(self):
        # Тот же итог в другом порядке: заявку приняли, потом заказ отменили.
        # Раньше возврат заявки в «Одобрена» снимал вещь с полки, а обратная
        # отметка «получена» её уже не возвращала — штука терялась.
        order = self.заказать(self.платье, quantity=2)            # 5 → 3
        действие(self.панель, self.заказы, "отправить", order)
        заявка = self.заявка_на_возврат(order)
        self.править(заявка, status="received")
        self.assertEqual(self.остаток(), 4)
        self.править(order, status="cancelled")
        self.assertEqual(self.остаток(), 5)
        self.править(заявка, status="approved")
        self.assertEqual(self.остаток(), 5)
        self.править(заявка, status="received")
        self.assertEqual(self.остаток(), 5)

    def test_отклонённую_заявку_не_открыть_заново_поверх_новой(self):
        # После отказа покупатель подаёт заявку на те же вещи заново. Если бы
        # старую можно было вернуть в «получена», склад вырос бы больше купленного.
        order = self.заказать(self.платье, quantity=2)            # 5 → 3
        действие(self.панель, self.заказы, "выполнить", order)
        первая = self.заявка_на_возврат(order, quantity=2)
        self.править(первая, status="declined", answer="Нет фото брака.")
        вторая = self.заявка_на_возврат(order, quantity=2)
        self.assertNotEqual(первая.pk, вторая.pk)
        self.править(вторая, status="received")
        self.assertEqual(self.остаток(), 5)
        url = reverse("admin:main_returnrequest_change", args=[первая.pk])
        self.панель.post(url, dict(данные_формы(self.панель.get(url)), status="received"))
        первая.refresh_from_db()
        self.assertEqual(первая.status, ReturnRequest.Status.DECLINED)
        self.assertEqual(self.остаток(), 5)                        # куплено 2 — вернулось 2
        # Третью заявку на те же вещи подать уже нельзя: всё возвращено
        self.покупатель.post(reverse("shop:account_return_new", args=[order.pk]),
                             {"item-%d" % order.items.get().pk: 1, "reason": "Ещё раз",
                              "refund_details": "СБП: +7 926 712 12 76, Т-Банк"})
        self.assertEqual(ReturnRequest.objects.count(), 2)

    def test_перепроданную_вещь_нельзя_снять_со_склада(self):
        # Вещь приняли по возврату, она вернулась на полку, и её купили снова.
        # Раньше «Одобрена» ничего не снимала (остаток и так 0), а обратная
        # отметка «получена» прибавляла вещь, которой уже нет.
        order = self.заказать(self.платье, quantity=5)            # 5 → 0
        действие(self.панель, self.заказы, "выполнить", order)
        заявка = self.заявка_на_возврат(order)
        self.править(заявка, status="received")
        self.assertEqual(self.остаток(), 1)
        self.заказать(self.платье, quantity=1)                     # вернувшуюся вещь купили
        self.assertEqual(self.остаток(), 0)

        url = reverse("admin:main_returnrequest_change", args=[заявка.pk])
        for статус in ("approved", "declined"):
            with self.subTest(статус=статус):
                ответ = self.панель.post(url, данные_формы(self.панель.get(url), status=статус))
                self.assertContains(ответ, "снова продана")
                заявка.refresh_from_db()
                self.assertEqual(заявка.status, ReturnRequest.Status.RECEIVED)
                self.assertEqual(self.остаток(), 0)
        # Довести заявку до конца по-прежнему можно
        self.вернуть_деньги(заявка)
        self.assertEqual(self.остаток(), 0)

    def test_возврат_по_уже_отменённому_заказу_склад_не_трогает(self):
        order = self.заказать(self.платье, quantity=2)            # 5 → 3
        действие(self.панель, self.заказы, "отправить", order)
        заявка = self.заявка_на_возврат(order)
        self.править(order, status="cancelled")                    # все вещи вернулись отменой
        self.assertEqual(self.остаток(), 5)
        self.править(заявка, status="received")
        self.assertEqual(self.остаток(), 5)
        self.править(заявка, status="declined")
        self.assertEqual(self.остаток(), 5)


@override_settings(**НАСТРОЙКИ)
class ПанельНеТеряетНабранноеТест(Основа):

    def test_страницы_панели_продлевают_подтверждение(self):
        страница = self.панель.get(reverse("admin:main_product_add"))
        self.assertContains(страница, "admin/keepalive.js")
        self.assertContains(страница, 'data-ping="%s"' % reverse("admin:keepalive"))
        self.assertContains(страница, 'data-enter="%s"' % reverse("shop:admin_enter"))

        # Отметку состарили на десять минут — запрос скрипта её обновляет
        session = self.панель.session
        session[ADMIN_CONFIRMED] -= 600
        session.save()
        прежняя = self.панель.session[ADMIN_CONFIRMED]
        ответ = self.панель.get(reverse("admin:keepalive"))
        self.assertEqual(ответ.status_code, 200)
        self.assertTrue(ответ.json()["csrf"])
        self.assertGreater(self.панель.session[ADMIN_CONFIRMED], прежняя + 500)

    def test_закрытая_панель_отвечает_переадресацией_а_не_данными(self):
        session = self.панель.session
        session[ADMIN_CONFIRMED] -= ADMIN_IDLE + 1
        session.save()
        ответ = self.панель.get(reverse("admin:keepalive"))
        self.assertEqual(ответ.status_code, 302)       # скрипт по ней понимает: форму не слать
        # Покупателю и гостю адрес ничего не продлевает и не открывает
        self.assertEqual(self.покупатель.get(reverse("admin:keepalive")).status_code, 302)
        self.assertEqual(self.сайт.get(reverse("admin:keepalive")).status_code, 302)
        # На странице входа скрипта нет
        вход = self.сайт.get(reverse("admin:login"))
        self.assertNotContains(вход, "keepalive.js")

    def test_выйти_можно_и_из_закрывшейся_панели(self):
        # Раньше «Выйти» после часа простоя отправляло на страницу пароля, а
        # сессия сайта оставалась жива: кабинет был открыт следующему за компьютером
        session = self.панель.session
        session[ADMIN_CONFIRMED] -= ADMIN_IDLE + 1
        session.save()
        self.assertEqual(self.панель.get(reverse("admin:index")).status_code, 302)   # панель закрыта
        self.панель.post(reverse("admin:logout"))
        self.assertNotIn("_auth_user_id", self.панель.session)
        self.assertEqual(self.панель.get(reverse("shop:account_orders")).status_code, 302)
        # Выход — только отправкой формы: по ссылке (GET) чужая страница его не дёрнет
        другой = Client()
        в_админку(другой, User.objects.create_user("второй", password=ПАРОЛЬ, is_staff=True))
        другой.get(reverse("admin:logout"))
        self.assertIn("_auth_user_id", другой.session)

    def test_из_панели_на_сайт_и_обратно_без_лишнего_пароля(self):
        главная = self.панель.get(reverse("admin:index"))
        self.assertContains(главная, '<a href="/">')              # «Открыть сайт» в шапке
        # Панель уже открыта: кнопка на сайте ведёт прямо в неё
        ответ = self.панель.get(reverse("shop:admin_enter"))
        self.assertRedirects(ответ, reverse("admin:index"), fetch_redirect_response=False)
        # А без подтверждения — по-прежнему страница с паролем
        сотрудник = Client()
        сотрудник.force_login(User.objects.create_user("worker", password=ПАРОЛЬ, is_staff=True))
        self.assertEqual(сотрудник.get(reverse("shop:admin_enter")).status_code, 200)


@override_settings(**НАСТРОЙКИ)
class БаллыУбраныТест(Основа):
    """Балльной системы нет: ни на сайте, ни в панели, ни в расчёте заказа."""

    СЛЕДЫ = ("балл", "Балл", "лояльност", "bonus")

    def без_следов(self, ответ, имя):
        self.assertEqual(ответ.status_code, 200, имя)
        for слово in self.СЛЕДЫ:
            # В оферте, согласованной с банком, «акции лояльности» — одна из целей
            # обработки персональных данных (п. 10.2), а не балльная программа
            if имя == "offer" and слово == "лояльност":
                continue
            self.assertNotContains(ответ, слово, msg_prefix=имя)

    def test_на_сайте_нет_ни_слова_о_баллах(self):
        платье = товар(price=1000, stock=20)
        order = self.заказать(платье, quantity=2)
        self.покупатель.post(reverse("shop:cart_add"), {"slug": платье.slug, "size": "M"})
        for имя in ("home", "catalog", "cart", "checkout", "delivery", "about", "contacts",
                    "office", "offer", "privacy", "terms", "account_orders", "account_profile",
                    "account_addresses", "account_returns"):
            with self.subTest(страница=имя):
                self.без_следов(self.покупатель.get(reverse("shop:" + имя)), имя)
        for имя in ("login", "register"):
            with self.subTest(страница=имя):
                self.без_следов(self.сайт.get(reverse("shop:" + имя)), имя)
        self.без_следов(self.покупатель.get(
            reverse("shop:checkout_done", args=[order.public_id])), "checkout_done")

    def test_страницы_и_раздела_баллов_больше_нет(self):
        self.assertEqual(self.покупатель.get("/account/loyalty/").status_code, 404)
        for имя in ("shop:account_loyalty", "admin:main_bonusentry_changelist"):
            with self.subTest(адрес=имя), self.assertRaises(NoReverseMatch):
                reverse(имя)
        for адрес in (reverse("admin:index"),
                      reverse("admin:main_shopsettings_change", args=[ShopSettings.get().pk]),
                      reverse("admin:main_order_changelist")):
            with self.subTest(адрес=адрес):
                self.без_следов(self.панель.get(адрес), адрес)

    def test_заказ_считается_без_скидок_и_начислений(self):
        платье = товар(price=1000, stock=20)
        # Поле из старой формы оформления сервер больше не читает
        order = self.заказать(платье, quantity=2, bonus="600")
        self.assertEqual(order.total, 2000 + 350)
        карточка = self.панель.get(reverse("admin:main_order_change", args=[order.pk]))
        self.без_следов(карточка, "карточка заказа")
        действие(self.панель, reverse("admin:main_order_changelist"), "выполнить", order)
        order.refresh_from_db()
        self.assertEqual(order.total, 2350)
        self.assertFalse(hasattr(order, "bonus_earned"))
        # Письма о заказе — тоже без баллов
        for письмо in mail.outbox:
            for слово in self.СЛЕДЫ:
                self.assertNotIn(слово, письмо.body)
