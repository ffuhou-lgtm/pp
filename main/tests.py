# -*- coding: utf-8 -*-
"""
Проверки каталога, админки и защиты.

    python manage.py test main

В демо-копии база — встроенная SQLite: Django создаёт для тестов отдельную
временную базу в памяти и удаляет её по окончании — рабочая db.sqlite3 не
затрагивается. Фотографии пишутся во временную папку, настоящая media/ тоже
не трогается.

Каждая проверка защиты воспроизводит конкретную атаку, а не просто
проверяет настройку: подмену заголовка, перебор пароля, опасный путь.
"""

import io
import os
import shutil
import tempfile
import time
from decimal import Decimal
from unittest import skipUnless

from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image, features

from .admin_site import ADMIN_CONFIRMED, ADMIN_SESSION_AGE, LOGIN_LIMIT_IP, LOGIN_LIMIT_USER
from .checks import check_production_settings
from .models import (Category, Collection, Color, DeliveryMethod, Product,
                     ProductPhoto, ProductSize, ShopSettings, транслит)
from .validators import validate_upload

ПАПКА = tempfile.mkdtemp(prefix="gd-tests-")
НАСТРОЙКИ = dict(
    MEDIA_ROOT=ПАПКА,
    PRIVATE_ROOT=os.path.join(ПАПКА, "private"),
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    PHOTO_VARIANTS_IN_BACKGROUND=False,
    MAIL_IN_BACKGROUND=False,
    # В демо-копии в .env стоит ADMIN_2FA=0, чтобы входить в панель без
    # приложения на телефоне. Тесты входа по коду проверяют штатный режим.
    ADMIN_2FA=True,
)
ПАРОЛЬ = "Пароль-для-тестов-2026"


def в_админку(client, user):
    """Сотрудник вошёл и подтвердил пароль — как после формы входа в админку."""
    client.force_login(user)
    session = client.session
    session[ADMIN_CONFIRMED] = time.time()
    session.save()


def ввести_код(client, user, адрес=None):
    """Второй шаг входа в панель (main/two_factor.py): код, как его покажет телефон."""
    from . import totp
    from .models import TwoFactor

    адрес = адрес or reverse("shop:admin_code")
    client.get(адрес)
    ключ = TwoFactor.objects.get(user=user).secret
    return client.post(адрес, {"code": totp.code_at(ключ, totp.current_step())})


def tearDownModule():
    shutil.rmtree(ПАПКА, ignore_errors=True)


def картинка(name="photo.jpg", size=(600, 800), fmt="JPEG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, (140, 110, 80)).save(buffer, fmt)
    return SimpleUploadedFile(name, buffer.getvalue())


def платье(**kwargs):
    kwargs.setdefault("name", "Платье изо льна")
    kwargs.setdefault("category", Category.objects.get(slug="dress"))
    return Product.objects.create(**kwargs)


def менеджер_каталога():
    user = User.objects.create_user("zakazchik", password="Пароль-заказчика-2026", is_staff=True)
    user.groups.add(Group.objects.get(name="Менеджер каталога"))
    return user


# --- Модели ----------------------------------------------------------------------
@override_settings(**НАСТРОЙКИ)
class КаталогТест(TestCase):

    def test_стартовые_данные(self):
        self.assertEqual(set(Category.objects.values_list("slug", flat=True)),
                         {"dress", "knit", "suit", "shirt", "tee"})
        self.assertEqual(set(Collection.objects.values_list("slug", flat=True)),
                         {"new", "women", "men", "kids", "sale"})
        self.assertTrue(ShopSettings.get().delivery_returns)

        права = set(Group.objects.get(name="Менеджер каталога")
                    .permissions.values_list("codename", flat=True))
        # 41: ещё четыре — на видео товара (миграция 0022)
        self.assertEqual(len(права), 41)
        # Тексты сайта: смотреть и править, но не добавлять и не удалять
        self.assertTrue({"view_sitetext", "change_sitetext"} <= права)
        self.assertFalse({"add_sitetext", "delete_sitetext"} & права)
        self.assertIn("change_order", права)
        self.assertIn("change_returnrequest", права)
        self.assertNotIn("delete_order", права)
        # Балльной системы нет: ни прав на неё, ни самой записи о модели
        self.assertFalse([право for право in права if "bonus" in право])
        self.assertFalse(Permission.objects.filter(codename__contains="bonus").exists())
        self.assertFalse(ContentType.objects.filter(app_label="main", model="bonusentry").exists())
        self.assertIn("add_product", права)
        self.assertIn("delete_productphoto", права)
        self.assertIn("change_deliverymethod", права)
        self.assertIn("add_store", права)
        # Право есть, но удалить можно только непроданный черновик (ProductAdmin)
        self.assertIn("delete_product", права)
        self.assertNotIn("delete_deliverymethod", права)
        self.assertNotIn("change_user", права)

    def test_способы_доставки(self):
        цены = dict(DeliveryMethod.objects.values_list("name", "price"))
        self.assertEqual(цены, {"Самовывоз": 0, "Курьер по Москве": 350, "Доставка по России": 200})
        курьер = DeliveryMethod.objects.get(name="Курьер по Москве")
        self.assertEqual(курьер.price_for(Decimal("9000")), 350)
        курьер.free_from = Decimal("8000")
        self.assertEqual(курьер.price_for(Decimal("8000")), 0)
        self.assertEqual(курьер.price_for(Decimal("7999")), 350)

    def test_чек_по_умолчанию_усн_доходы_без_ндс(self):
        настройки = ShopSettings.get()
        self.assertEqual((настройки.taxation, настройки.vat), ("usn_income", "none"))
        настройки.vat = "vat20"  # такой ставки в чеке Т-Банка больше нет
        with self.assertRaises(ValidationError) as ошибка:
            настройки.full_clean()
        self.assertIn("vat", ошибка.exception.message_dict)

    def test_заказчик_правит_доставку_и_настройки(self):
        в_админку(self.client, менеджер_каталога())
        for адрес in (reverse("admin:main_deliverymethod_changelist"),
                      reverse("admin:main_deliverymethod_add"),
                      reverse("admin:main_shopsettings_change", args=[1])):
            self.assertEqual(self.client.get(адрес).status_code, 200, адрес)
        курьер = DeliveryMethod.objects.get(name="Курьер по Москве")
        ответ = self.client.post(reverse("admin:main_deliverymethod_delete", args=[курьер.pk]),
                                 {"post": "yes"})
        self.assertEqual(ответ.status_code, 403)
        self.assertTrue(DeliveryMethod.objects.filter(pk=курьер.pk).exists())

    @skipUnless(connection.vendor == "postgresql",
                "представление site_users есть только в PostgreSQL")
    def test_пользователи_видны_в_pgadmin(self):
        менеджер_каталога()
        with connection.cursor() as cursor:
            cursor.execute("SELECT username, is_staff, groups FROM site_users")
            self.assertIn(("zakazchik", True, "Менеджер каталога"), cursor.fetchall())
            cursor.execute("SELECT column_name FROM information_schema.columns "
                           "WHERE table_name = 'site_users'")
            self.assertNotIn("password", {row[0] for row in cursor.fetchall()})

    def test_транслит(self):
        self.assertEqual(транслит("Платье изо льна, горчица"), "plate-izo-lna-gorchitsa")

    def test_адрес_и_артикул_заполняются_сами(self):
        первое = платье(price=5400)
        второе = платье(price=5400)
        self.assertEqual(первое.slug, "plate-izo-lna")
        self.assertEqual(второе.slug, "plate-izo-lna-2")
        self.assertEqual(первое.article, "GT-%05d" % первое.pk)

    def test_без_цены_не_публикуется(self):
        товар = платье(is_published=True)
        товар.refresh_from_db()
        self.assertFalse(товар.is_published)

    def test_цена_до_скидки_должна_быть_больше(self):
        товар = Product(name="Футболка", category=Category.objects.get(slug="tee"),
                        price=Decimal("1900"), old_price=Decimal("1500"))
        with self.assertRaises(ValidationError) as ошибка:
            товар.full_clean()
        self.assertIn("old_price", ошибка.exception.message_dict)

    def test_условия_публикации(self):
        товар = платье(price=5400)
        self.assertEqual(len(товар.publish_problems()), 2)
        ProductSize.objects.create(product=товар, label="M", stock=3)
        ProductPhoto.objects.create(product=товар, image=картинка())
        self.assertEqual(товар.publish_problems(), [])

    def test_фото_ужимается_и_получает_варианты(self):
        with self.captureOnCommitCallbacks(execute=True):
            фото = ProductPhoto.objects.create(product=платье(price=1),
                                               image=картинка(size=(2400, 3200)))
        with Image.open(фото.image.path) as снимок:
            self.assertEqual(max(снимок.size), 2000)
        основа = os.path.splitext(фото.image.path)[0]
        self.assertTrue(os.path.exists(основа + ".webp"))
        self.assertTrue(os.path.exists(основа + "-560.jpg"))
        if features.check("avif"):
            self.assertTrue(os.path.exists(основа + ".avif"))

    def test_доставка_общая_или_своя(self):
        товар = платье(price=1)
        self.assertEqual(товар.delivery_text, ShopSettings.get().delivery_returns)
        товар.delivery_returns = "Возврат не принимается"
        self.assertEqual(товар.delivery_text, "Возврат не принимается")


# --- Загрузка файлов ---------------------------------------------------------------
@override_settings(**НАСТРОЙКИ)
class ЗагрузкаТест(TestCase):

    def test_пускает_только_jpeg_png_webp(self):
        with self.assertRaises(ValidationError):
            validate_upload(картинка("a.gif", fmt="GIF"))
        validate_upload(картинка("a.png", fmt="PNG"))

    def test_огромная_сторона_отсекается_по_заголовку(self):
        with self.assertRaises(ValidationError):
            validate_upload(картинка("wide.png", size=(12000, 100), fmt="PNG"))

    def test_потерянный_файл_не_ломает_товар(self):
        фото = ProductPhoto.objects.create(product=платье(price=1), image=картинка())
        os.remove(фото.image.path)
        фото.refresh_from_db()
        фото.full_clean()   # раньше здесь падало: проверка читала файл с диска

    def test_путь_баннера_без_лишнего(self):
        with self.assertRaises(ValidationError):
            Collection(name="Лето", slug="summer", banner="../../etc/passwd").full_clean()
        Collection(name="Лето", slug="summer2", banner="banners/banner-field").full_clean()


# --- Админка -----------------------------------------------------------------------
@override_settings(**НАСТРОЙКИ)
class АдминкаТест(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.разработчик = User.objects.create_superuser("razrab", "dev@example.com", ПАРОЛЬ)

    def setUp(self):
        cache.clear()
        в_админку(self.client, self.разработчик)

    def форма(self, **изменения):
        данные = {
            "collections": [Collection.objects.get(slug="new").pk,
                            Collection.objects.get(slug="women").pk],
            "category": Category.objects.get(slug="suit").pk,
            "name": "Костюм с бомбером",
            "description": "Плотный футер.",
            "slug": "",
            "article": "",
            "size_grid": "women",
            "price": "8200",
            "old_price": "",
            "care": "92% хлопок\nСтирка при 30°",
            "delivery_returns": "",
            "color": "",
            "material": "",
            "is_published": "on",
            "position": "0",
            "photos-TOTAL_FORMS": "0", "photos-INITIAL_FORMS": "0",
            "photos-MIN_NUM_FORMS": "0", "photos-MAX_NUM_FORMS": "1000",
            "videos-TOTAL_FORMS": "0", "videos-INITIAL_FORMS": "0",
            "videos-MIN_NUM_FORMS": "0", "videos-MAX_NUM_FORMS": "1000",
            "sizes-TOTAL_FORMS": "0", "sizes-INITIAL_FORMS": "0",
            "sizes-MIN_NUM_FORMS": "0", "sizes-MAX_NUM_FORMS": "1000",
            "_save": "Сохранить",
        }
        данные.update(изменения)
        return данные

    def отправить(self, данные, **kwargs):
        ответ = self.client.post(reverse("admin:main_product_add"), данные, **kwargs)
        if ответ.status_code == 200 and ответ.context and "adminform" in ответ.context:
            self.fail("Форма не сохранилась: %s" % ответ.context["adminform"].form.errors)
        return ответ

    def test_главная_с_кнопкой(self):
        ответ = self.client.get(reverse("admin:index"))
        self.assertContains(ответ, reverse("admin:main_product_add"))
        self.assertContains(ответ, "Добавить товар")

    def test_товар_по_шагам(self):
        ответ = self.отправить(self.форма(
            new_photos=[картинка("a.jpg"), картинка("b.jpg"), картинка("c.jpg")]))
        self.assertEqual(ответ.status_code, 302)

        товар = Product.objects.get(name="Костюм с бомбером")
        self.assertTrue(товар.is_published)
        self.assertEqual(товар.photos.count(), 3)
        self.assertEqual(list(товар.sizes.values_list("label", flat=True)),
                         ["XS", "S", "M", "L", "XL"])
        self.assertEqual(set(товар.collections.values_list("slug", flat=True)), {"new", "women"})
        self.assertEqual(товар.care_lines, ["92% хлопок", "Стирка при 30°"])

    def test_форма_шагами_с_таблицами_на_месте(self):
        ответ = self.client.get(reverse("admin:main_product_add"))
        html = ответ.content.decode()
        шаг_фото = html.index("3. Фотографии")
        таблица_фото = html.index('id="photos-group"')
        шаг_название = html.index("4. Название и описание")
        таблица_размеров = html.index('id="sizes-group"')
        шаг_цена = html.index("6. Цена")
        self.assertTrue(шаг_фото < таблица_фото < шаг_название < таблица_размеров < шаг_цена)

    def test_без_фото_остаётся_черновиком(self):
        ответ = self.отправить(self.форма(), follow=True)
        товар = Product.objects.get(name="Костюм с бомбером")
        self.assertFalse(товар.is_published)
        self.assertContains(ответ, "черновик")

    def test_не_больше_30_фото_за_раз(self):
        файлы = [картинка("p%d.jpg" % n, size=(40, 50)) for n in range(31)]
        ответ = self.client.post(reverse("admin:main_product_add"), self.форма(new_photos=файлы))
        self.assertEqual(ответ.status_code, 200)
        self.assertContains(ответ, "до 30 фото")
        self.assertFalse(Product.objects.filter(name="Костюм с бомбером").exists())

    def test_копия_товара(self):
        исходный = платье(price=5400)
        ProductSize.objects.create(product=исходный, label="M", stock=4)
        ProductPhoto.objects.create(product=исходный, image=картинка())

        ответ = self.client.post(reverse("admin:main_product_changelist"),
                                 {"action": "создать_копию", "_selected_action": [исходный.pk]})

        копия = Product.objects.exclude(pk=исходный.pk).get()
        self.assertRedirects(ответ, reverse("admin:main_product_change", args=[копия.pk]),
                             fetch_redirect_response=False)
        self.assertFalse(копия.is_published)
        self.assertEqual(копия.photos.count(), 0)
        self.assertEqual(list(копия.sizes.values_list("label", "stock")), [("M", 0)])

    def test_образец_цвета_без_встроенного_стиля(self):
        Color.objects.create(name="Хаки", hex="#6f6a4e")
        ответ = self.client.get(reverse("admin:main_color_changelist"))
        self.assertContains(ответ, 'fill="#6f6a4e"')
        self.assertNotContains(ответ, 'style="background')

    def test_менеджер_видит_только_каталог(self):
        менеджер = менеджер_каталога()
        # Непроданный товар удалить можно, даже опубликованный (test_product_page)
        товар = платье(price=1, is_published=True)
        в_админку(self.client, менеджер)
        self.assertEqual(self.client.get(reverse("admin:main_product_add")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:auth_user_changelist")).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("admin:main_product_delete", args=[товар.pk])).status_code, 200)
        self.assertContains(self.client.get(reverse("admin:main_product_changelist")),
                            'value="delete_selected"')


# --- Защита входа и заголовки --------------------------------------------------------
@override_settings(**НАСТРОЙКИ)
class ЗащитаТест(TestCase):

    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser("razrab", "dev@example.com", ПАРОЛЬ)

    def setUp(self):
        cache.clear()
        self.вход = reverse("admin:login")

    def test_перебор_с_одного_адреса(self):
        for _ in range(LOGIN_LIMIT_IP):
            self.client.post(self.вход, {"username": "razrab", "password": "неверный"})
        # Даже верный пароль в это окно не проходит — иначе перебор бы продолжился
        ответ = self.client.post(self.вход, {"username": "razrab", "password": ПАРОЛЬ})
        self.assertEqual(ответ.status_code, 429)

    @override_settings(TRUST_PROXY=True)
    def test_подмена_x_forwarded_for_не_обходит_ограничение(self):
        # Злоумышленник меняет первый адрес в заголовке на каждом запросе.
        # Последний дописывает наш nginx — он и считается.
        for n in range(LOGIN_LIMIT_IP):
            self.client.post(self.вход, {"username": "someone%d" % n, "password": "x"},
                             HTTP_X_FORWARDED_FOR="10.0.0.%d, 203.0.113.7" % n)
        ответ = self.client.post(self.вход, {"username": "razrab", "password": ПАРОЛЬ},
                                 HTTP_X_FORWARDED_FOR="10.9.9.9, 203.0.113.7")
        self.assertEqual(ответ.status_code, 429)

    def test_перебор_одного_логина_с_разных_адресов(self):
        for n in range(LOGIN_LIMIT_USER):
            self.client.post(self.вход, {"username": "razrab", "password": "неверный"},
                             REMOTE_ADDR="198.51.100.%d" % n)
        ответ = self.client.post(self.вход, {"username": "razrab", "password": ПАРОЛЬ},
                                 REMOTE_ADDR="198.51.100.250")
        self.assertEqual(ответ.status_code, 429)

    def test_сессия_админки_12_часов(self):
        ответ = self.client.post(self.вход, {"username": "razrab", "password": ПАРОЛЬ,
                                             "next": reverse("admin:index")})
        ввести_код(self.client, User.objects.get(username="razrab"), ответ["Location"])
        self.assertEqual(self.client.session.get_expiry_age(), ADMIN_SESSION_AGE)

    def test_заголовки_защиты(self):
        ответ = self.client.get(self.вход)
        политика = ответ.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'none'", политика)
        self.assertIn("script-src 'self'", политика)
        self.assertIn("frame-ancestors 'none'", политика)
        self.assertEqual(ответ.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(ответ.headers.get("X-Content-Type-Options"), "nosniff")


# --- Проверки перед выкладкой ---------------------------------------------------------
class ВыкладкаТест(TestCase):

    @override_settings(SECRET_KEY="django-insecure-" + "x" * 60, ADMIN_URL="admin/", TRUST_PROXY=False)
    def test_ловит_небезопасные_настройки(self):
        коды = {problem.id for problem in check_production_settings(None)}
        self.assertEqual(коды, {"main.E001", "main.E002", "main.W001"})

    @override_settings(SECRET_KEY="k9#Lm2!vQ8@wZ4$tR7^yU1&iO5*pA3(sD6)fG0_hJ-kL=xC+vBnM4",
                       ADMIN_URL="upravlenie-x7k2/", TRUST_PROXY=True)
    def test_боевые_настройки_проходят(self):
        self.assertEqual(check_production_settings(None), [])


# --- Атаки: XSS и SQL-инъекции --------------------------------------------------------
def форма_товара(**изменения):
    данные = {
        "collections": [Collection.objects.get(slug="new").pk],
        "category": Category.objects.get(slug="suit").pk,
        "name": "Костюм", "description": "", "slug": "", "article": "",
        "size_grid": "", "price": "8200", "old_price": "", "care": "",
        "delivery_returns": "", "color": "", "material": "", "position": "0",
        "photos-TOTAL_FORMS": "0", "photos-INITIAL_FORMS": "0",
        "photos-MIN_NUM_FORMS": "0", "photos-MAX_NUM_FORMS": "1000",
        "videos-TOTAL_FORMS": "0", "videos-INITIAL_FORMS": "0",
        "videos-MIN_NUM_FORMS": "0", "videos-MAX_NUM_FORMS": "1000",
        "sizes-TOTAL_FORMS": "0", "sizes-INITIAL_FORMS": "0",
        "sizes-MIN_NUM_FORMS": "0", "sizes-MAX_NUM_FORMS": "1000",
        "_save": "Сохранить",
    }
    данные.update(изменения)
    return данные


@override_settings(**НАСТРОЙКИ)
class АтакиТест(TestCase):
    """Сохранённый XSS и SQL-инъекции через всё, что можно ввести в админке.

    Злоумышленник — владелец учётной записи менеджера каталога: украденной или
    недобросовестной. Смотрим не на настройки, а на ответ сервера: сырая
    полезная нагрузка не должна появиться в HTML ни на одной странице, а
    запрос с инъекцией — ни уронить сайт, ни изменить базу.
    """

    XSS_SCRIPT = '<script>alert("xss")</script>'
    XSS_IMG = '<img src=x onerror=alert("xss")>'

    @classmethod
    def setUpTestData(cls):
        cls.админ = User.objects.create_superuser("razrab", "dev@example.com", ПАРОЛЬ)
        cls.менеджер = менеджер_каталога()

    def setUp(self):
        cache.clear()

    def assertНетВнедрения(self, ответ, адрес=""):
        self.assertNotContains(ответ, "<script>alert(", msg_prefix=адрес)
        self.assertNotContains(ответ, "<img src=x onerror", msg_prefix=адрес)
        self.assertNotContains(ответ, "<svg onload", msg_prefix=адрес)

    # --- XSS --------------------------------------------------------------------
    def test_xss_в_названиях_товара_и_коллекции(self):
        коллекция = Collection.objects.create(name=self.XSS_IMG, slug="evil")
        товар = платье(name=self.XSS_SCRIPT, price=5400)
        товар.collections.add(коллекция)
        в_админку(self.client, self.менеджер)
        for адрес in (reverse("admin:index"),
                      reverse("admin:main_product_changelist"),
                      reverse("admin:main_product_change", args=[товар.pk]),
                      reverse("admin:main_product_add"),
                      reverse("admin:main_collection_changelist")):
            ответ = self.client.get(адрес)
            self.assertEqual(ответ.status_code, 200, адрес)
            self.assertНетВнедрения(ответ, адрес)

    def test_xss_в_общем_тексте_доставки(self):
        # Единственный текст заказчика, который Django выводит через |safe:
        # описание шага 8. Экранировать его обязан linebreaksbr.
        настройки = ShopSettings.get()
        настройки.delivery_returns = self.XSS_IMG + "\nВторая строка"
        настройки.save()
        в_админку(self.client, self.менеджер)
        for адрес in (reverse("admin:main_product_add"),
                      reverse("admin:main_shopsettings_change", args=[1])):
            ответ = self.client.get(адрес)
            self.assertEqual(ответ.status_code, 200, адрес)
            self.assertНетВнедрения(ответ, адрес)
        ответ = self.client.get(reverse("admin:main_product_add"))
        self.assertContains(ответ, "&lt;img src=x onerror")   # текст виден — как текст
        self.assertContains(ответ, "<br>Вторая строка")        # переносы строк целы

    def test_xss_в_сообщениях_админки(self):
        товар = платье(name=self.XSS_SCRIPT, price=5400)
        в_админку(self.client, self.менеджер)
        ответ = self.client.post(reverse("admin:main_product_changelist"),
                                 {"action": "опубликовать", "_selected_action": [товар.pk]},
                                 follow=True)
        self.assertContains(ответ, "Не опубликованы")
        self.assertНетВнедрения(ответ)

    def test_xss_в_имени_загружаемого_файла(self):
        в_админку(self.client, self.менеджер)
        файл = картинка("<svg onload=alert(1)>.gif", fmt="GIF")
        ответ = self.client.post(reverse("admin:main_product_add"), форма_товара(new_photos=[файл]))
        self.assertEqual(ответ.status_code, 200)
        self.assertContains(ответ, "в формате GIF")   # ошибка с именем файла показана
        self.assertНетВнедрения(ответ)

    def test_xss_через_окно_новой_категории(self):
        в_админку(self.client, self.менеджер)
        ответ = self.client.post(
            reverse("admin:main_category_add") + "?_popup=1",
            {"name": "</script><script>alert(1)</script>", "slug": "popup-evil",
             "position": "0", "_popup": "1"})
        self.assertEqual(ответ.status_code, 200)
        self.assertNotContains(ответ, "<script>alert(1)</script>")

    def test_образец_цвета_в_обход_проверки_модели(self):
        # Запись попала в базу мимо формы — например, импортом
        Color.objects.create(name="Цвет", slug="evil", hex='"><svg>')
        в_админку(self.client, self.админ)
        ответ = self.client.get(reverse("admin:main_color_changelist"))
        self.assertEqual(ответ.status_code, 200)
        self.assertNotContains(ответ, '"><svg>')

    # --- SQL-инъекции -----------------------------------------------------------
    def test_sql_инъекция_в_поиске(self):
        платье(price=5400)
        в_админку(self.client, self.админ)
        адрес = reverse("admin:main_product_changelist")
        for нагрузка in ("' OR '1'='1",
                         "%'; DROP TABLE main_product; --",
                         "') UNION SELECT password FROM auth_user --"):
            ответ = self.client.get(адрес, {"q": нагрузка})
            self.assertEqual(ответ.status_code, 200, нагрузка)
            self.assertEqual(ответ.context["cl"].result_count, 0, нагрузка)
            self.assertNotContains(ответ, "argon2")
        self.assertEqual(Product.objects.count(), 1)

    def test_sql_инъекция_в_фильтрах_и_сортировке(self):
        платье(price=5400)
        в_админку(self.client, self.админ)
        адрес = reverse("admin:main_product_changelist")
        # Значение фильтра не число — админка отказывает, запрос не строится
        self.assertIn(self.client.get(адрес, {"category__id__exact": "1 OR 1=1"}).status_code, (200, 302))
        # Сортировка с инъекцией отбрасывается
        self.assertEqual(self.client.get(адрес, {"o": "1;DROP TABLE main_product"}).status_code, 200)
        # Фильтр через связи, которых нет в list_filter, — запрещён
        self.assertEqual(
            self.client.get(адрес, {"color__products__article__regex": ".*"}).status_code, 400)
        self.assertEqual(Product.objects.count(), 1)

    def test_sql_инъекция_при_входе(self):
        ответ = self.client.post(reverse("admin:login"),
                                 {"username": "razrab' OR '1'='1' --", "password": "' OR '1'='1"})
        self.assertEqual(ответ.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sql_символы_сохраняются_как_текст(self):
        название = "Платье'); DROP TABLE main_product; --"
        товар = платье(name=название, price=1, description='" OR 1=1 --')
        товар.refresh_from_db()
        self.assertEqual(товар.name, название)
        self.assertEqual(Product.objects.filter(name__contains="DROP TABLE").count(), 1)
