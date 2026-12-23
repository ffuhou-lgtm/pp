# -*- coding: utf-8 -*-
"""
Каталог: категории, коллекции, цвета, товары, размеры, фотографии, а также
настройки магазина (общий текст «Доставка и возврат», срок возврата) и способы
доставки с ценами.

Модели устроены под то, как заказчик заводит товар в админке, — по шагам:
коллекции → категория → фото → название и описание → размеры → цена →
состав и уход → доставка и возврат → публикация. Поля Product идут в том
же порядке, чтобы форму было легко сверять с моделью.

Про сортировку. У базы правило Russian_Russia.1251, поменять его у готовой
базы нельзя. Миграция 0001 завела отдельное правило «russian», им помечены
все поля, которые читает человек. Без этого латиница вставала бы перед
кириллицей, а «Костюм-двойка» — перед «костюм 10». Артикулу и адресу на
сайте правило не нужно: их не читают, а сверяют.
"""

import os
import re
import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (MaxValueValidator, MinValueValidator, RegexValidator,
                                    validate_email)
from django.db import models
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone

from . import images, texts, workdays
from .storage import private_storage
from .validators import validate_proof, validate_upload, validate_video

ПРАВИЛО = "russian"

# Что заводится при первом запуске (миграция 0003_catalog_start). Дальше
# заказчик добавляет свои категории и коллекции прямо в админке.
РАЗДЕЛЫ = (
    ("dress", "Платья"),
    ("knit", "Трикотаж"),
    ("suit", "Костюмы"),
    ("shirt", "Рубашки"),
    ("tee", "Футболки"),
)

ПОДБОРКИ = (
    ("new", "Новинки"),
    ("women", "Женское"),
    ("men", "Мужское"),
    ("kids", "Детское"),
    ("sale", "Распродажа"),
)

# Сетки для поля «Заполнить размерами». Добавляют строки с остатком 0 —
# заказчику остаётся вписать количество.
РАЗМЕРНЫЕ_СЕТКИ = {
    "women": ("Женская: XS–XL", ("XS", "S", "M", "L", "XL")),
    "men": ("Мужская: S–XXL", ("S", "M", "L", "XL", "XXL")),
    "one": ("Один размер", ("Единый",)),
}

# Баннеры страниц коллекций — файлы лежат в static/img/banners. Новый баннер
# добавляет разработчик: кладёт файлы и дописывает строку сюда.
БАННЕРЫ = (
    ("", "Как у каталога — интерьер"),
    ("banners/banner-interior", "Интерьер"),
    ("banners/banner-field", "Поле"),
    ("banners/banner-forest", "Лес"),
    ("banners/banner-palms", "Пальмы"),
    ("banners/banner-wheat", "Пшеница"),
    ("banners/banner-women", "Женское: осенний двор после дождя"),
    ("banners/banner-men", "Мужское: у калитки в морось"),
    ("banners/banner-new", "Новинки: Москва вечером"),
)

ДОСТАВКА_ПО_УМОЛЧАНИЮ = (
    "Самовывоз из офиса бесплатно, курьер по Москве от 350 ₽.\n"
    "На возврат 14 дней."
)


# --- Адрес на сайте ------------------------------------------------------------
# Серверный django.utils.text.slugify кириллицу не переводит, а выбрасывает:
# у товара «Платье» адрес вышел бы пустым. В браузере адрес подставляет
# скрипт админки, но если его не было — выручает эта таблица.
_ТРАНСЛИТ = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def транслит(text):
    """«Платье изо льна, горчица» → «plate-izo-lna-gorchitsa»."""
    text = "".join(_ТРАНСЛИТ.get(ch, ch) for ch in (text or "").lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def уникальный_адрес(model, base, pk=None, max_length=120):
    """Свободный адрес: занят «plate» — берём «plate-2», потом «plate-3»."""
    base = (base or "item")[: max_length - 4].strip("-") or "item"
    занятые = model.objects.exclude(pk=pk) if pk else model.objects.all()
    candidate, n = base, 2
    while занятые.filter(slug=candidate).exists():
        candidate = "%s-%d" % (base, n)
        n += 1
    return candidate


# --- Справочники ---------------------------------------------------------------
class Category(models.Model):
    """Что это за вещь: платье, костюм, рубашка.

    Категория у товара одна. Не путать с коллекцией: в коллекциях вещь
    может состоять сразу в нескольких.
    """

    name = models.CharField("название", max_length=80, db_collation=ПРАВИЛО)
    slug = models.SlugField("код", max_length=40, unique=True, blank=True,
                            help_text="Заполнится сам из названия.")
    position = models.PositiveSmallIntegerField("порядок", default=0)

    class Meta:
        verbose_name = "категория"
        verbose_name_plural = "категории"
        ordering = ("position", "name")

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = уникальный_адрес(Category, транслит(self.name), self.pk, 40)
        super().save(*args, **kwargs)


class Collection(models.Model):
    """Раздел витрины: новинки, женское, мужское, детское, распродажа.

    Товар входит сразу в несколько — костюм бывает и новинкой, и женским,
    и в распродаже. Отсюда «многие ко многим», а не поле у товара.
    """

    name = models.CharField("название", max_length=80, db_collation=ПРАВИЛО,
                            help_text="Так коллекция называется в меню и в подвале сайта.")
    slug = models.SlugField("код", max_length=40, unique=True, blank=True,
                            help_text="Адрес страницы коллекции. Заполнится сам из названия; "
                                      "после создания не меняется.")
    title = models.CharField("заголовок страницы", max_length=120, blank=True,
                             db_collation=ПРАВИЛО,
                             help_text="Крупная надпись на странице коллекции. Пусто — название.")
    eyebrow = models.CharField("надзаголовок", max_length=120, blank=True,
                               db_collation=ПРАВИЛО)
    banner = models.CharField(
        "баннер", max_length=120, blank=True, choices=БАННЕРЫ,
        # Путь подставляется в адрес картинки. Пускаем только то, из чего
        # состоят имена файлов баннеров, — никаких «..», пробелов и кавычек.
        validators=[RegexValidator(
            r"^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)*$",
            "Путь из латинских букв, цифр, «-», «_» и «/» — например banners/banner-field",
        )],
        help_text="Картинка наверху страницы коллекции. У «Новинок», «Женского» и "
                  "«Мужского» поверх своей картинки идёт ролик; выберете другую — "
                  "ролика не будет, останется картинка.",
    )
    position = models.PositiveSmallIntegerField(
        "порядок", default=0, help_text="Чем меньше число, тем выше коллекция в меню.")
    show_in_menu = models.BooleanField(
        "показывать в меню", default=True,
        help_text="Снимите — коллекция пропадёт из меню и подвала, но откроется по ссылке.")

    class Meta:
        verbose_name = "коллекция"
        verbose_name_plural = "коллекции"
        ordering = ("position", "name")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("shop:collection", args=[self.slug])

    @property
    def banner_sources(self):
        """Баннер страницы коллекции: {"avif": …, "webp": …, "jpg": …}."""
        return banner_files(self.banner or DEFAULT_BANNER)

    @property
    def banner_video(self):
        """Ролик в шапке коллекции или None.

        Ролики кладёт разработчик: static/video/collections/<код>.mp4. Нет
        файла — в шапке остаётся картинка.

        Ролик снят под «родной» баннер коллекции (banners/banner-<код>) и
        закрывает картинку целиком. Поэтому идёт только с ним: выбрали в
        админке другую картинку — на сайте будет она, а не прежний ролик.
        """
        if self.banner != "banners/banner-%s" % self.slug:
            return None
        return collection_video(self.slug)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = уникальный_адрес(Collection, транслит(self.name), self.pk, 40)
        super().save(*args, **kwargs)


# Баннер каталога и коллекций, которым свой не назначили
DEFAULT_BANNER = "banners/banner-interior"


def banner_files(name):
    """Адреса баннера в трёх форматах.

    Незнакомое имя — баннер по умолчанию. На сервере static() не находит
    файла в описи collectstatic и падает, а страница коллекции из-за
    опечатки в админке падать не должна.

    К адресу дописывается время правки файла, как у роликов коллекций: когда
    баннер заменили, браузер не показывает из кэша прежний.
    """
    try:
        return {вид: _с_версией("img/%s.%s" % (name, вид)) for вид in ("avif", "webp", "jpg")}
    except ValueError:
        return {вид: _с_версией("img/%s.%s" % (DEFAULT_BANNER, вид))
                for вид in ("avif", "webp", "jpg")}


def _с_версией(path):
    from django.contrib.staticfiles import finders

    url = static(path)
    found = finders.find(path)
    return "%s?v=%d" % (url, int(os.path.getmtime(found))) if found else url


def collection_video(slug):
    """Адрес ролика коллекции с временем правки файла — браузер не держит
    старый ролик в кэше, когда его заменили."""
    from django.contrib.staticfiles import finders

    path = "video/collections/%s.mp4" % slug
    found = finders.find(path) if slug else None
    if not found:
        return None
    return "%s?v=%d" % (static(path), int(os.path.getmtime(found)))


def default_banner_sources():
    return banner_files(DEFAULT_BANNER)


class Color(models.Model):
    """Цвет вещи — для фильтра на сайте."""

    name = models.CharField("название", max_length=40, db_collation=ПРАВИЛО)
    slug = models.SlugField("код", max_length=40, unique=True, blank=True,
                            help_text="Заполнится сам из названия.")
    hex = models.CharField(
        "образец", max_length=7, default="#cccccc",
        # Значение уходит в атрибут style. Кавычки шаблонизатор экранирует,
        # но подмешать в стиль лишние свойства можно, если пускать туда
        # что угодно. Пускаем только шестизначный цвет.
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$", "Цвет записывается как #a4243b")],
        help_text="Как #a4243b",
    )
    position = models.PositiveSmallIntegerField("порядок", default=0)

    class Meta:
        verbose_name = "цвет"
        verbose_name_plural = "цвета"
        ordering = ("position", "name")

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = уникальный_адрес(Color, транслит(self.name), self.pk, 40)
        super().save(*args, **kwargs)


class ShopSettings(models.Model):
    """Настройки магазина, которые заказчик правит сам. Запись всегда одна.

    - «Доставка и возврат» у большинства товаров одинаковая. Храним её здесь,
      чтобы при смене условий править одно место, а не сорок карточек;
    - почта, на которую приходят письма о новых заказах.

    Цены доставки — у каждого способа свои, модель DeliveryMethod. Ключи
    оплаты и пароль почты сюда не кладём: это секреты, им место в .env на
    сервере, а не в базе, которую видно из админки.
    """

    delivery_returns = models.TextField(
        "доставка и возврат", default=ДОСТАВКА_ПО_УМОЛЧАНИЮ, db_collation=ПРАВИЛО,
        help_text="Показывается у всех товаров, где не написан свой текст. "
                  "Каждый пункт — с новой строки.",
    )
    orders_email = models.EmailField(
        "почта для новых заказов", blank=True,
        help_text="Сюда будут приходить письма о каждом новом заказе.",
    )

    class OnDeliveryMode(models.TextChoices):
        ALL = "all", "При любой доставке"
        PICKUP = "pickup", "Только при самовывозе (в доставке — предоплата)"
        OFF = "off", "Выключена"

    on_delivery_mode = models.CharField(
        "оплата при получении", max_length=10, choices=OnDeliveryMode.choices,
        default=OnDeliveryMode.ALL,
        help_text="Оферта банка (п. 6.1) требует для доставки полной предоплаты. Если оставляете "
                  "«При любой доставке», оферту нужно заново согласовать с банком.",
    )
    invoice_enabled = models.BooleanField(
        "оплата по счёту для организаций", default=True,
        help_text="Вариант «По счёту» при оформлении заказа.",
    )
    payment_hold_minutes = models.PositiveSmallIntegerField(
        "срок на оплату онлайн, минут", default=60,
        validators=[MinValueValidator(15, "Не меньше 15 минут: покупателю нужно успеть "
                                          "ввести карту"),
                    MaxValueValidator(1440, "Не больше суток: всё это время вещи забронированы")],
        help_text="Столько вещи забронированы за неоплаченным заказом. Потом заказ отменяется "
                  "сам, вещи возвращаются на склад, покупателю уходит письмо.",
    )

    # Для онлайн-кассы. Сайт банку эти значения не передаёт: в его API нет таких
    # полей, система налогообложения и НДС настраиваются в кассе на стороне банка
    class Taxation(models.TextChoices):
        OSN = "osn", "ОСН — общая система"
        USN_INCOME = "usn_income", "УСН «доходы»"
        USN_INCOME_OUTCOME = "usn_income_outcome", "УСН «доходы минус расходы»"
        ESN = "esn", "ЕСХН"
        PATENT = "patent", "Патент"

    class Vat(models.TextChoices):
        NONE = "none", "Без НДС"
        VAT0 = "vat0", "НДС 0 %"
        VAT5 = "vat5", "НДС 5 %"
        VAT7 = "vat7", "НДС 7 %"
        VAT10 = "vat10", "НДС 10 %"
        VAT22 = "vat22", "НДС 22 %"

    taxation = models.CharField(
        "система налогообложения", max_length=20,
        choices=Taxation.choices, default=Taxation.USN_INCOME,
        help_text="Для справки: в чеке это настраивает банк в онлайн-кассе.",
    )
    vat = models.CharField(
        "ставка НДС в чеке", max_length=10, choices=Vat.choices, default=Vat.NONE,
        help_text="Для справки: в чеке это настраивает банк в онлайн-кассе. На УСН НДС "
                  "появляется, когда доход за год выше порога, — уточните у бухгалтера.",
    )
    return_days = models.PositiveSmallIntegerField(
        "срок возврата, дней", default=14,
        # При продаже через сайт покупатель вправе отказаться от вещи в течение
        # семи дней после получения (закон «О защите прав потребителей», ст. 26.1)
        validators=[MinValueValidator(7, "Не меньше 7 дней: это срок по закону о продаже "
                                         "через интернет")],
        help_text="Сколько дней после получения заказа вещь можно вернуть, не меньше 7. "
                  "Отсчёт — с того дня, когда заказ отмечен выполненным. Срок сам "
                  "подставляется на главную и в «Доставку». В оферте он вписан "
                  "отдельно (7 дней, как согласовано с банком): поменяли здесь — "
                  "нужна новая редакция оферты.",
    )

    class Meta:
        verbose_name = "настройки магазина"
        verbose_name_plural = "настройки магазина"

    def __str__(self):
        return "Настройки магазина"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        # Без этой записи у товаров пропал бы текст доставки. Не удаляем.
        return 0, {}

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class DeliveryMethod(models.Model):
    """Способ доставки на оформлении заказа: название, цена, срок.

    Стоимость доставки считает сервер по этой записи — цене из формы не
    доверяем. Ненужный способ не удаляют, а выключают: заказчику так
    проще вернуть его обратно.
    """

    class Kind(models.TextChoices):
        PICKUP = "pickup", "Самовывоз: покупатель забирает заказ в офисе"
        ADDRESS = "address", "Доставка: покупатель указывает адрес"

    name = models.CharField("название", max_length=80, db_collation=ПРАВИЛО)
    kind = models.CharField("что спросить у покупателя", max_length=10,
                            choices=Kind.choices, default=Kind.ADDRESS)
    price = models.DecimalField("цена, ₽", max_digits=10, decimal_places=2, default=0,
                                validators=[MinValueValidator(0)])
    free_from = models.DecimalField(
        "бесплатно от суммы, ₽", max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text="Если товаров в заказе на эту сумму или больше — доставка бесплатная. "
                  "Пусто — всегда по цене.",
    )
    note = models.CharField(
        "срок и условия", max_length=120, blank=True, db_collation=ПРАВИЛО,
        help_text="Покупатель увидит под названием, например: «Завтра, интервал выберете в СМС».",
    )
    is_active = models.BooleanField("показывать на сайте", default=True)
    position = models.PositiveSmallIntegerField("порядок", default=0)

    class Meta:
        verbose_name = "способ доставки"
        verbose_name_plural = "способы доставки"
        ordering = ("position", "id")

    def __str__(self):
        return self.name

    def price_for(self, goods_total):
        """Сколько стоит доставка заказа, в котором товаров на goods_total."""
        if self.free_from is not None and goods_total >= self.free_from:
            return Decimal("0")
        return self.price


class Store(models.Model):
    """Офис: адрес, метро, часы и точка на карте. Здесь же забирают заказы.

    Магазинов у бренда нет — есть офис. Запись обычно одна, но модель и
    страница выдержат и несколько адресов. Имя класса и таблицы осталось от
    «магазинов»: переименование задело бы права и заказы, а заказчик видит
    только подписи.

    Координаты удобно взять в Яндекс Картах: правый клик по зданию →
    «Что здесь?» → два числа вида 55.569014, 37.581990.
    """

    name = models.CharField("название", max_length=120, db_collation=ПРАВИЛО)
    address = models.CharField("адрес", max_length=200, db_collation=ПРАВИЛО)
    metro = models.CharField("метро", max_length=120, blank=True, db_collation=ПРАВИЛО)
    hours = models.CharField("часы работы", max_length=120, blank=True, db_collation=ПРАВИЛО,
                             help_text="Например: Пн–Вс 10:00–22:00")
    note = models.TextField("как найти", blank=True, db_collation=ПРАВИЛО)
    latitude = models.DecimalField("широта", max_digits=9, decimal_places=6,
                                   validators=[MinValueValidator(-90), MaxValueValidator(90)])
    longitude = models.DecimalField("долгота", max_digits=9, decimal_places=6,
                                    validators=[MinValueValidator(-180), MaxValueValidator(180)])
    position = models.PositiveSmallIntegerField("порядок", default=0)

    class Meta:
        verbose_name = "офис"
        verbose_name_plural = "офис"
        ordering = ("position", "name")

    def __str__(self):
        return self.name

    # Яндекс Карты ждут «долгота,широта», а маршрут — наоборот. Числа берём
    # через str(): язык сайта русский, и шаблон написал бы дробь через запятую.
    @property
    def map_point(self):
        return "%s,%s" % (self.longitude, self.latitude)

    @property
    def map_url(self):
        """Открыть эту точку в Яндекс Картах — на сайте или в приложении."""
        return "https://yandex.ru/maps/?" + urlencode(
            {"pt": self.map_point, "ll": self.map_point, "z": 17})

    @property
    def route_url(self):
        """Построить маршрут до офиса: откуда — Яндекс спросит сам."""
        return "https://yandex.ru/maps/?" + urlencode(
            {"rtext": "~%s,%s" % (self.latitude, self.longitude)})


def yandex_widget_url(stores):
    """Адрес встроенной Яндекс Карты с метками всех офисов. Пусто — офисов нет.

    Это готовый виджет Яндекса: ключ ему не нужен, а выглядит и двигается он
    как обычные Яндекс Карты. Страница показывает его во фрейме (frame-src в
    SECURE_CSP).
    """
    stores = list(stores)
    if not stores:
        return ""
    return "https://yandex.ru/map-widget/v1/?" + urlencode({
        "ll": stores[0].map_point,
        "z": 16 if len(stores) == 1 else 11,
        "pt": "~".join("%s,pm2rdm" % store.map_point for store in stores),
    })


# --- Покупатели ------------------------------------------------------------------
class Profile(models.Model):
    """То, чего нет в стандартной учётной записи: телефон и день рождения.

    Имя, фамилия и почта живут в самой учётной записи (таблица auth_user) —
    их не дублируем. Телефон и дата рождения — персональные данные по 152-ФЗ.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, verbose_name="пользователь",
                                on_delete=models.CASCADE, related_name="profile")
    phone = models.CharField("телефон", max_length=32, blank=True)
    birthday = models.DateField("дата рождения", null=True, blank=True)

    class Meta:
        verbose_name = "профиль"
        verbose_name_plural = "профили"

    def __str__(self):
        return "Профиль %s" % self.user


class Address(models.Model):
    """Адрес доставки в кабинете покупателя."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="пользователь",
                             on_delete=models.CASCADE, related_name="addresses")
    title = models.CharField("название", max_length=60, blank=True, db_collation=ПРАВИЛО,
                             help_text="Например: дом или работа")
    city = models.CharField("город", max_length=80, db_collation=ПРАВИЛО)
    street = models.CharField("улица", max_length=140, db_collation=ПРАВИЛО)
    building = models.CharField("дом", max_length=20)
    flat = models.CharField("квартира", max_length=20, blank=True)
    entrance = models.CharField("подъезд", max_length=20, blank=True)
    floor = models.CharField("этаж", max_length=20, blank=True)
    comment = models.CharField("что сказать курьеру", max_length=200, blank=True,
                               db_collation=ПРАВИЛО)
    postcode = models.CharField("индекс", max_length=10, blank=True)
    is_default = models.BooleanField("основной", default=False)

    class Meta:
        verbose_name = "адрес"
        verbose_name_plural = "адреса"
        ordering = ("-is_default", "id")

    def __str__(self):
        return self.full

    @property
    def full(self):
        parts = [self.postcode, self.city, self.street, self.building]
        if self.flat:
            parts.append("кв. %s" % self.flat)
        if self.entrance:
            parts.append("подъезд %s" % self.entrance)
        if self.floor:
            parts.append("этаж %s" % self.floor)
        return ", ".join(part for part in parts if part)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Основной адрес у человека один
        if self.is_default:
            (Address.objects.filter(user_id=self.user_id, is_default=True)
             .exclude(pk=self.pk).update(is_default=False))


# --- Заказы ----------------------------------------------------------------------
def delivery_proof_upload_to(instance, filename):
    """delivery/2026/10/261025-001-3f9a1c2b.jpg — без исходного имени файла.

    Имя с телефона («IMG_…») или скана может содержать фамилию покупателя, а
    случайный хвост не даёт угадать соседний файл по номеру заказа.
    """
    import secrets

    from django.utils import timezone

    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".pdf"):
        ext = ".bin"
    return "delivery/%s/%s-%s%s" % (timezone.localdate().strftime("%Y/%m"), instance.number,
                                    secrets.token_hex(4), ext)


class Order(models.Model):
    """Заказ с сайта.

    Имя, телефон и адрес — персональные данные по 152-ФЗ. Доставку, названия
    и цены заказ хранит копией: завтра они поменяются, а в заказе должно
    остаться то, на что человек согласился.
    """

    class Status(models.TextChoices):
        NEW = "new", "Новый"
        CONFIRMED = "confirmed", "Подтверждён"
        SHIPPED = "shipped", "Отправлен"
        DONE = "done", "Выполнен"
        CANCELLED = "cancelled", "Отменён"

    class Payment(models.TextChoices):
        # Картой или через СБП, банк «Авангард»: main/payments.py, PAYMENTS.md
        ONLINE = "online", "Картой или через СБП на сайте"
        ON_DELIVERY = "on_delivery", "При получении"
        INVOICE = "invoice", "По счёту для организаций"

    class PaymentStatus(models.TextChoices):
        PENDING = "pending", "Ожидает оплаты"
        PAID = "paid", "Оплачен"
        FAILED = "failed", "Не прошла"
        # Два последних ставятся сами по журналу возвратов денег (Refund)
        PARTIAL = "partial", "Частично возвращён"
        REFUNDED = "refunded", "Возвращён"

    number = models.CharField("номер", max_length=20, unique=True, editable=False)
    # Номер идёт подряд и угадывается, поэтому страница заказа открывается по
    # случайному ключу — и только тому, кто заказ оформил
    public_id = models.UUIDField("ключ страницы заказа", default=uuid.uuid4, unique=True,
                                 editable=False)
    # Ключ формы оформления: второй заказ с тем же ключом база не примет —
    # защита от двойного нажатия «Подтвердить заказ»
    idempotency_key = models.CharField("ключ формы", max_length=64, unique=True, null=True,
                                       blank=True, editable=False)
    status = models.CharField("статус", max_length=20, choices=Status.choices,
                              default=Status.NEW)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="покупатель",
                             on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="orders")

    first_name = models.CharField("имя", max_length=150, db_collation=ПРАВИЛО)
    last_name = models.CharField("фамилия", max_length=150, blank=True, db_collation=ПРАВИЛО)
    phone = models.CharField("телефон", max_length=32)
    email = models.EmailField("почта", blank=True)

    delivery_method = models.ForeignKey(DeliveryMethod, verbose_name="способ доставки",
                                        on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name="orders")
    delivery_name = models.CharField("доставка", max_length=80, db_collation=ПРАВИЛО)
    store = models.ForeignKey(Store, verbose_name="офис самовывоза", on_delete=models.SET_NULL,
                              null=True, blank=True, related_name="orders")
    address = models.CharField("адрес доставки", max_length=400, blank=True,
                               db_collation=ПРАВИЛО)
    comment = models.TextField("комментарий", blank=True, db_collation=ПРАВИЛО)
    shipping = models.DecimalField("стоимость доставки", max_digits=10, decimal_places=2,
                                   default=0)

    payment = models.CharField("оплата", max_length=20, choices=Payment.choices,
                               default=Payment.ON_DELIVERY)
    payment_status = models.CharField("статус оплаты", max_length=20,
                                      choices=PaymentStatus.choices,
                                      default=PaymentStatus.PENDING)
    payment_reference = models.CharField("номер платежа", max_length=100, blank=True)
    paid_at = models.DateTimeField("оплачен", null=True, blank=True)

    total = models.DecimalField("сумма", max_digits=10, decimal_places=2, default=0)
    # Банк вправе запросить по любой оплате картой или СБП подтверждение, что
    # заказ вручён, — храним три года. Файл в закрытом хранилище: на листе
    # курьера имя, адрес и подпись покупателя (main/storage.py)
    delivery_proof = models.FileField(
        "подтверждение вручения", blank=True, storage=private_storage,
        upload_to=delivery_proof_upload_to, validators=[validate_proof],
        help_text="Фото или скан подписанного листа курьера, накладной службы доставки или "
                  "расписки при самовывозе: JPEG, PNG, WebP или PDF до 12 МБ. Банк вправе "
                  "запросить его по любой оплате картой или СБП, храним три года. Файл "
                  "открывается только в панели.")
    # Отмена возвращает вещи на склад ровно один раз (main/orders.py)
    stock_returned = models.BooleanField("вещи возвращены на склад", default=False,
                                         editable=False)
    created_at = models.DateTimeField("создан", auto_now_add=True)
    # Когда покупатель получил заказ: от этого дня считается срок возврата
    done_at = models.DateTimeField("выполнен", null=True, blank=True, editable=False)
    updated_at = models.DateTimeField("изменён", auto_now=True)

    class Meta:
        verbose_name = "заказ"
        verbose_name_plural = "заказы"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self):
        return "Заказ %s" % self.number

    # Отмена — последний статус. Она уже вернула вещи на склад, и заказ,
    # возвращённый в работу, продавал бы вещи, которых за ним больше нет.
    # Нужен тот же заказ — оформляют новый.
    @classmethod
    def from_db(cls, db, field_names, values):
        order = super().from_db(db, field_names, values)
        order._status_in_db = order.__dict__.get("status")
        return order

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self._status_in_db = self.__dict__.get("status")

    def save(self, *args, **kwargs):
        """Сохраняет заказ, подбирая номер: дата и порядковый за день (260912-001).

        Берём следующий за наибольшим. Сравниваем сначала по длине, потом по
        строке: иначе «…-999» оказывался «больше» «…-1000», и после тысячного
        заказа за день номер переставал подбираться.
        """
        if (getattr(self, "_status_in_db", None) == self.Status.CANCELLED
                and self.status != self.Status.CANCELLED):
            raise ValueError("Отменённый заказ %s нельзя вернуть в работу" % self.number)
        self._status_in_db = self.status
        if self.status == self.Status.DONE and self.done_at is None:
            from django.utils import timezone

            self.done_at = timezone.now()
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "done_at"}
        if self.number:
            return super().save(*args, **kwargs)

        from django.db import IntegrityError, transaction
        from django.db.models.functions import Length
        from django.utils import timezone

        prefix = timezone.localdate().strftime("%y%m%d")
        for _ in range(10):
            last = (Order.objects.filter(number__startswith=prefix + "-")
                    .order_by(Length("number").desc(), "-number")
                    .values_list("number", flat=True).first())
            self.number = "%s-%03d" % (prefix, int(last.split("-")[1]) + 1 if last else 1)
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                # Второй заказ с тем же ключом формы: номер тут ни при чём
                if self.idempotency_key and Order.objects.filter(
                        idempotency_key=self.idempotency_key).exists():
                    self.number = ""
                    raise
        self.number = ""
        raise IntegrityError("не удалось подобрать номер заказа для %s" % prefix)

    @property
    def customer_payment_state(self):
        """Состояние оплаты словами для кабинета покупателя или пустая строка.

        Подписи статуса оплаты в админке рассчитаны на колонку таблицы
        («Не прошла», «Возвращён»), а в кабинете стоят после способа оплаты и
        должны читаться сами. У отменённого неоплаченного заказа ничего не
        пишем: «ожидает оплаты» там читалось бы как долг.
        """
        статус = self.payment_status
        if статус == self.PaymentStatus.PENDING:
            return "" if self.status == self.Status.CANCELLED else "ожидает оплаты"
        return {
            self.PaymentStatus.PAID: "оплачен",
            self.PaymentStatus.FAILED: "оплата не прошла",
            self.PaymentStatus.PARTIAL: "деньги возвращены частично",
            self.PaymentStatus.REFUNDED: "деньги возвращены",
        }.get(статус, "")

    @property
    def goods_total(self):
        """Сумма товаров без доставки."""
        return sum((item.subtotal for item in self.items.all()), Decimal("0"))

    def mark_paid(self, reference=""):
        """Отмечает оплату. Повторная отметка ничего не меняет.

        Отметка — один запрос «поставь, если ещё не оплачен». Уведомление
        банка, возврат покупателя на сайт и фоновая сверка могут прийти
        одновременно; при «прочитать, потом записать» оба увидели бы
        «не оплачен» и письмо об оплате ушло бы дважды. Здесь True получит
        только один.
        """
        from django.utils import timezone

        now = timezone.now()
        fields = {"payment_status": self.PaymentStatus.PAID, "paid_at": now, "updated_at": now}
        if reference:
            fields["payment_reference"] = reference
        # Отмечаем только неоплаченный: «Возвращён» и «Частично возвращён» ставит
        # журнал возвратов, и повторная отметка не должна их затирать
        changed = (Order.objects.filter(pk=self.pk, payment_status__in=(
                       self.PaymentStatus.PENDING, self.PaymentStatus.FAILED))
                   .update(**fields))
        if not changed:
            # Оплату уже отметил кто-то другой: показываем то, что в базе
            self.refresh_from_db(fields=["payment_status", "paid_at", "payment_reference",
                                         "updated_at"])
            return False
        for name, value in fields.items():
            setattr(self, name, value)
        return True

    @property
    def refunded(self):
        """Сколько денег вернули по заказу (журнал Refund). Неудавшиеся не считаем."""
        return (self.refunds.exclude(state=Refund.State.FAILED)
                .aggregate(s=models.Sum("amount"))["s"] or Decimal("0"))

    @property
    def can_pay(self):
        """Можно ли ещё заплатить онлайн: заказ в работе и деньги не поступили."""
        return (self.payment == self.Payment.ONLINE
                and self.status in (self.Status.NEW, self.Status.CONFIRMED)
                and self.payment_status in (self.PaymentStatus.PENDING, self.PaymentStatus.FAILED))

    @property
    def paid_attempt(self):
        """Оплата через банк, по которой пришли деньги."""
        return self.attempts.filter(status=PaymentAttempt.Status.PAID).order_by("paid_at").first()

    def apply_refunds(self):
        """Ставит статус оплаты по журналу возвратов: частично или полностью возвращён.

        Если записей не осталось (ошибочную удалили, возврат по СБП не прошёл) —
        заказ снова «Оплачен». Обновляем одним запросом, как и отметку оплаты.
        """
        from django.utils import timezone

        вернули = self.refunded
        if вернули >= self.total:
            статус = self.PaymentStatus.REFUNDED
        elif вернули > 0:
            статус = self.PaymentStatus.PARTIAL
        elif self.payment_status in (self.PaymentStatus.PARTIAL, self.PaymentStatus.REFUNDED):
            статус = self.PaymentStatus.PAID
        else:
            return
        if self.payment_status != статус:
            self.payment_status = статус
            self.updated_at = timezone.now()
            Order.objects.filter(pk=self.pk).update(payment_status=статус,
                                                    updated_at=self.updated_at)

    @property
    def bank_number(self):
        """Номер заказа для банка: только цифры, как просит банк («261025-001» → «261025001»).

        Повторов не бывает: первые шесть цифр — всегда дата, остальное — номер за день.
        """
        return self.number.replace("-", "")


class OrderItem(models.Model):
    """Позиция заказа: копия названия, артикула, размера и цены на момент покупки."""

    order = models.ForeignKey(Order, verbose_name="заказ", on_delete=models.CASCADE,
                              related_name="items")
    product = models.ForeignKey("Product", verbose_name="товар", on_delete=models.SET_NULL,
                                null=True, blank=True, related_name="order_items")
    product_name = models.CharField("название", max_length=200, db_collation=ПРАВИЛО)
    article = models.CharField("артикул", max_length=40, blank=True)
    size = models.CharField("размер", max_length=20, blank=True)
    price = models.DecimalField("цена", max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField("количество", default=1)

    class Meta:
        verbose_name = "позиция"
        verbose_name_plural = "позиции"
        ordering = ("id",)

    def __str__(self):
        return "%s × %d" % (self.product_name, self.quantity)

    @property
    def subtotal(self):
        return self.price * self.quantity


# --- Товар ---------------------------------------------------------------------
class Product(models.Model):
    """Вещь в каталоге."""

    # 1. Коллекции
    collections = models.ManyToManyField(
        Collection, verbose_name="коллекции", blank=True, related_name="products",
    )
    # 2. Категория
    category = models.ForeignKey(
        Category, verbose_name="категория", on_delete=models.PROTECT,
        related_name="products",
    )
    # 3. Фотографии — отдельная модель ProductPhoto ниже

    # 4. Название и описание
    name = models.CharField("название", max_length=200, db_collation=ПРАВИЛО)
    description = models.TextField("описание", blank=True, db_collation=ПРАВИЛО)
    slug = models.SlugField("адрес на сайте", max_length=120, unique=True, blank=True,
                            help_text="Заполнится сам из названия.")
    # null, а не пустая строка: у уникального поля пустых строк может быть
    # только одна, а незаполненных артикулов — сколько угодно.
    article = models.CharField("артикул", max_length=40, unique=True, null=True,
                               blank=True, help_text="Пусто — присвоится сам: GT-00001.")

    # 5. Размеры — отдельная модель ProductSize ниже

    # 6. Цена. Пустая допустима: черновик можно завести и без неё.
    price = models.DecimalField("цена, ₽", max_digits=10, decimal_places=2,
                                null=True, blank=True, validators=[MinValueValidator(0)])
    old_price = models.DecimalField(
        "цена до скидки, ₽", max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text="Только если идёт скидка — на сайте эта цена будет зачёркнута.",
    )

    # 7. Состав и уход
    care = models.TextField(
        "состав и уход", blank=True, db_collation=ПРАВИЛО,
        help_text="Каждый пункт с новой строки: «92% хлопок, 8% эластан», «Стирка при 30°».",
    )

    # 8. Доставка и возврат
    delivery_returns = models.TextField(
        "свой текст о доставке и возврате", blank=True, db_collation=ПРАВИЛО,
        help_text="Оставьте пустым — покажется общий текст для всех товаров.",
    )

    # 9. Цвет и материал
    color = models.ForeignKey(Color, verbose_name="цвет", on_delete=models.SET_NULL,
                              null=True, blank=True, related_name="products")
    material = models.CharField("материал", max_length=60, blank=True,
                                db_collation=ПРАВИЛО)

    # 10. Публикация
    is_published = models.BooleanField(
        "опубликован", default=False,
        help_text="Пока галочки нет, товар — черновик и на сайте не виден.",
    )
    position = models.PositiveIntegerField("порядок на витрине", default=0,
                                           help_text="Меньше — выше.")
    created_at = models.DateTimeField("добавлен", auto_now_add=True)
    updated_at = models.DateTimeField("изменён", auto_now=True)

    class Meta:
        verbose_name = "товар"
        verbose_name_plural = "товары"
        ordering = ("position", "-created_at")
        indexes = [
            models.Index(fields=["is_published", "position"]),
            models.Index(fields=["category", "is_published"]),
        ]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("shop:product", args=[self.slug])

    def clean(self):
        if (self.price is not None and self.old_price is not None
                and self.old_price <= self.price):
            raise ValidationError({
                "old_price": "Цена до скидки должна быть больше текущей — "
                             "иначе на сайте скидки не будет видно.",
            })

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = уникальный_адрес(Product, транслит(self.name), self.pk, 120)
        # Без цены товар на витрине показать нечем — оставляем черновиком.
        # Фото и размеры проверяет админка: они сохраняются после самого
        # товара, и здесь их ещё не видно.
        if self.is_published and self.price is None:
            self.is_published = False
        super().save(*args, **kwargs)
        if not self.article:
            self.article = свободный_артикул(self.pk)
            Product.objects.filter(pk=self.pk).update(article=self.article)

    def publish_problems(self):
        """Чего не хватает, чтобы показать товар на сайте. Пусто — всё есть."""
        problems = []
        if self.price is None:
            problems.append("не указана цена")
        if not self.pk or not self.photos.exists():
            problems.append("нет ни одной фотографии")
        if not self.pk or not self.sizes.exists():
            problems.append("не указан ни один размер")
        return problems

    # --- Для шаблонов сайта -----------------------------------------------------
    @property
    def cover(self):
        """Обложка — первая фотография. Берётся из prefetch, если он был."""
        photos = list(self.photos.all())
        return photos[0] if photos else None

    @property
    def still_url(self):
        """Адрес обложки или заглушка.

        Имя из готового сайта: там обложка звалась «снимком». Сохранено,
        чтобы перенесённые шаблоны заработали без переписывания.
        """
        cover = self.cover
        return cover.image_url if cover else static("img/icons/placeholder.svg")

    @property
    def still_alt(self):
        cover = self.cover
        return cover.alt_text if cover else self.name

    @property
    def still_sources(self):
        cover = self.cover
        return cover.sources if cover else {}

    @property
    def looks(self):
        """Кадры для слайдера — все фотографии, кроме обложки."""
        return self.photos.all()[1:]

    @property
    def care_lines(self):
        return [line.strip() for line in self.care.splitlines() if line.strip()]

    @property
    def delivery_text(self):
        return self.delivery_returns.strip() or ShopSettings.get().delivery_returns

    @property
    def has_discount(self):
        return bool(self.price is not None and self.old_price and self.old_price > self.price)

    @property
    def in_stock(self):
        return any(size.stock > 0 for size in self.sizes.all())


def свободный_артикул(pk):
    """GT-00042 для товара №42; если занят вручную — GT-00042-2."""
    base = "GT-%05d" % pk
    candidate, n = base, 2
    while Product.objects.filter(article=candidate).exclude(pk=pk).exists():
        candidate = "%s-%d" % (base, n)
        n += 1
    return candidate


class ProductSize(models.Model):
    """Размер и сколько штук его в наличии.

    Остаток лежит у размера, а не у товара: XS может закончиться, когда L
    ещё на полке, и покупателю надо показать именно это.
    """

    product = models.ForeignKey(Product, verbose_name="товар",
                                on_delete=models.CASCADE, related_name="sizes")
    label = models.CharField("размер", max_length=20)
    stock = models.PositiveIntegerField("в наличии, шт.", default=0)
    position = models.PositiveSmallIntegerField("порядок", default=0)

    class Meta:
        verbose_name = "размер"
        verbose_name_plural = "размеры"
        ordering = ("position", "id")
        constraints = [
            # Два размера M у одного товара — два остатка на одну полку.
            # Имя латиницей: оно видно в psql, дампах и ошибках базы.
            models.UniqueConstraint(fields=["product", "label"],
                                    name="one_size_label_per_product"),
        ]

    def __str__(self):
        return "%s — %s" % (self.product.name, self.label)


def photo_upload_to(instance, filename):
    """products/<адрес товара>/<случайное имя>.jpg

    Имя случайное: у файлов с телефона оно вида IMG_0001.jpg и совпадает у
    разных съёмок, а русские имена файлов на сервере — лишняя морока.
    """
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    folder = instance.product.slug if instance.product_id else "photos"
    return "products/%s/%s%s" % (folder, uuid.uuid4().hex[:12], ext)


class ProductPhoto(models.Model):
    """Фотография товара. Первая по порядку — обложка, остальные — в слайдере."""

    product = models.ForeignKey(Product, verbose_name="товар",
                                on_delete=models.CASCADE, related_name="photos")
    image = models.ImageField("фото", upload_to=photo_upload_to,
                              validators=[validate_upload])
    alt = models.CharField(
        "описание фото", max_length=200, blank=True, db_collation=ПРАВИЛО,
        help_text="Что на снимке — для незрячих покупателей и поисковиков.",
    )
    position = models.PositiveSmallIntegerField("порядок", default=0)

    class Meta:
        verbose_name = "фотография"
        verbose_name_plural = "фотографии"
        ordering = ("position", "id")

    def __str__(self):
        return "%s, фото %d" % (self.product.name, self.position)

    @property
    def image_url(self):
        try:
            return self.image.url
        except ValueError:
            return ""

    @property
    def alt_text(self):
        return self.alt or self.product.name

    @property
    def sources(self):
        return images.urls(self.image)


def video_upload_to(instance, filename):
    """videos/<адрес товара>/<случайное имя>.mp4

    Ролики — отдельно от фотографий: ежедневная копия их не берёт, у них
    своя, и только когда они поменялись (deploy/backup-db.sh). Расширение
    всегда .mp4: другое проверка не пропустит.
    """
    folder = instance.product.slug if instance.product_id else "videos"
    return "videos/%s/%s.mp4" % (folder, uuid.uuid4().hex[:12])


def video_poster_upload_to(instance, filename):
    """videos/<адрес товара>/<случайное имя>.jpg — обложка ролика."""
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    folder = instance.product.slug if instance.product_id else "videos"
    return "videos/%s/%s%s" % (folder, uuid.uuid4().hex[:12], ext)


class ProductVideo(models.Model):
    """Ролик товара. На странице товара идёт сразу после обложки — без
    звука, по кругу и только пока его видно на экране."""

    product = models.ForeignKey(Product, verbose_name="товар",
                                on_delete=models.CASCADE, related_name="videos")
    file = models.FileField(
        "видео", upload_to=video_upload_to, validators=[validate_video],
        help_text="MP4 (H.264) до 100 МБ. Лучше вертикальный, 3:4 — кадр на странице "
                  "товара такой же, лишнее по краям обрежется.",
    )
    poster = models.ImageField(
        "обложка", upload_to=video_poster_upload_to, blank=True,
        validators=[validate_upload],
        help_text="Картинка, которая видна, пока ролик грузится. Можно не загружать — "
                  "тогда виден первый кадр ролика.",
    )
    position = models.PositiveSmallIntegerField("порядок", default=0)

    class Meta:
        verbose_name = "видео"
        verbose_name_plural = "видео"
        ordering = ("position", "id")

    def __str__(self):
        return "%s, видео %d" % (self.product.name, self.position)

    @property
    def file_url(self):
        try:
            return self.file.url
        except ValueError:
            return ""

    @property
    def poster_url(self):
        try:
            return self.poster.url if self.poster else ""
        except ValueError:
            return ""


# --- Возвраты ---------------------------------------------------------------------
def сегодня():
    """Не используется, но удалять нельзя: на функцию ссылается старая
    миграция 0013 (таблица баллов, убрана миграцией 0020)."""
    from django.utils import timezone

    return timezone.localdate()


class ReturnRequest(models.Model):
    """Заявка на возврат: что возвращают, почему и на каком шаге заявка.

    «Деньги возвращены» и «Отказ» — последние статусы. После первого деньги
    уже у покупателя. После второго покупатель вправе подать новую заявку на
    те же вещи; если бы отказ можно было отменить, две заявки на одну вещь
    вернули бы её на склад дважды. Ошиблись с отказом — покупатель подаёт
    заявку заново.
    """

    class Status(models.TextChoices):
        NEW = "new", "Новая"
        APPROVED = "approved", "Одобрена"
        RECEIVED = "received", "Вещь получена"
        REFUNDED = "refunded", "Деньги возвращены"
        DECLINED = "declined", "Отказ"

    # После этих статусов заявку не меняют (см. описание класса)
    ОКОНЧАТЕЛЬНЫЕ = (Status.REFUNDED, Status.DECLINED)

    order = models.ForeignKey(Order, verbose_name="заказ", on_delete=models.CASCADE,
                              related_name="returns")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="покупатель",
                             on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="returns")
    status = models.CharField("статус", max_length=20, choices=Status.choices,
                              default=Status.NEW)
    reason = models.TextField("причина", db_collation=ПРАВИЛО)
    # Оферта, п. 7.11: деньги за заказ, оплаченный не через банк на сайте,
    # возвращают на счёт, указанный в заявлении. Номер карты целиком не
    # принимаем (main/orders.py, ReturnForm) — только телефон для СБП или счёт
    refund_details = models.TextField(
        "куда вернуть деньги", blank=True, db_collation=ПРАВИЛО,
        help_text="Покупатель указывает, если платил не через банк на сайте: телефон для "
                  "перевода по СБП и банк или реквизиты счёта. Персональные данные.")
    answer = models.TextField("ответ магазина", blank=True, db_collation=ПРАВИЛО)
    # Вещи вернулись на склад (main/orders.py) — ровно один раз
    stock_returned = models.BooleanField("вещи возвращены на склад", default=False,
                                         editable=False)
    created_at = models.DateTimeField("создана", auto_now_add=True)
    updated_at = models.DateTimeField("изменена", auto_now=True)

    class Meta:
        verbose_name = "возврат"
        verbose_name_plural = "возвраты"
        ordering = ("-created_at",)

    def __str__(self):
        return "Возврат по заказу %s" % self.order.number

    @classmethod
    def from_db(cls, db, field_names, values):
        заявка = super().from_db(db, field_names, values)
        заявка._status_in_db = заявка.__dict__.get("status")
        return заявка

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self._status_in_db = self.__dict__.get("status")

    def save(self, *args, **kwargs):
        прежний = getattr(self, "_status_in_db", None)
        if прежний in self.ОКОНЧАТЕЛЬНЫЕ and self.status != прежний:
            raise ValueError("Заявка закрыта (%s): статус не меняют"
                             % self.Status(прежний).label)
        self._status_in_db = self.status
        super().save(*args, **kwargs)

    @property
    def amount(self):
        """Сколько денег вернуть: цена возвращаемых вещей, как в заказе."""
        return sum((item.subtotal for item in self.items.all()), Decimal("0"))

    # Сроки по оферте: ответ — 5 рабочих дней (п. 7.8), деньги — 10 (п. 7.11)
    ДНЕЙ_НА_ОТВЕТ = 5
    ДНЕЙ_НА_ДЕНЬГИ = 10

    @property
    def answer_due(self):
        return workdays.срок(self.created_at, self.ДНЕЙ_НА_ОТВЕТ)

    @property
    def refund_due(self):
        return workdays.срок(self.created_at, self.ДНЕЙ_НА_ДЕНЬГИ)

    def overdue(self, today=None):
        """Что просрочено: «ответ», «деньги» или пустая строка."""
        from django.utils import timezone

        if self.status in self.ОКОНЧАТЕЛЬНЫЕ:
            return ""
        today = today or timezone.localdate()
        if today > self.refund_due:
            return "деньги"
        if self.status == self.Status.NEW and today > self.answer_due:
            return "ответ"
        return ""


class ReturnItem(models.Model):
    request = models.ForeignKey(ReturnRequest, verbose_name="заявка", on_delete=models.CASCADE,
                                related_name="items")
    order_item = models.ForeignKey(OrderItem, verbose_name="позиция заказа",
                                   on_delete=models.CASCADE, related_name="returns")
    quantity = models.PositiveIntegerField("количество", default=1)

    class Meta:
        verbose_name = "вещь к возврату"
        verbose_name_plural = "вещи к возврату"
        ordering = ("id",)

    def __str__(self):
        return "%s × %d" % (self.order_item.product_name, self.quantity)

    @property
    def subtotal(self):
        return self.order_item.price * self.quantity


# --- Возвраты денег ------------------------------------------------------------------
class PaymentAttempt(models.Model):
    """Попытка оплаты заказа через банк: один ticket, одна попытка.

    Покупатель может пробовать несколько раз, поэтому попыток у заказа
    бывает много, а деньги должны прийти по одной. Логика — main/payments.py.
    Номера карты здесь нет: его видит только банк.
    """

    class Method(models.TextChoices):
        CARD = "card", "Банковской картой"
        SBP = "sbp", "Через СБП"

    class Status(models.TextChoices):
        PENDING = "pending", "Ждём оплату"
        PAID = "paid", "Деньги получены"
        FAILED = "failed", "Не прошла"
        CANCELLED = "cancelled", "Отменена"

    order = models.ForeignKey(Order, verbose_name="заказ", on_delete=models.PROTECT,
                              related_name="attempts")
    method = models.CharField("способ", max_length=10, choices=Method.choices)
    ticket = models.CharField("ticket", max_length=64, unique=True)
    amount = models.PositiveBigIntegerField("сумма, копеек")
    status = models.CharField("состояние", max_length=10, choices=Status.choices,
                              default=Status.PENDING)
    bank_id = models.CharField("номер в банке", max_length=32, blank=True)
    # Ответ покупателя в ссылке возврата сверяем с ними, но оплату по нему не засчитываем
    ok_code = models.CharField(max_length=32, blank=True, editable=False)
    failure_code = models.CharField(max_length=32, blank=True, editable=False)
    bank_status = models.SmallIntegerField("статус в банке", null=True, blank=True)
    auth_code = models.CharField("код авторизации", max_length=32, blank=True)
    rrn = models.CharField("RRN", max_length=32, blank=True)
    # Лишняя оплата (заказ отменён или уже оплачен) — деньги отправлены обратно
    extra_refunded = models.BooleanField("лишняя оплата возвращена", default=False)
    # Банк советует сохранять, откуда пришло уведомление (раздел 3.2)
    notified_at = models.DateTimeField("уведомление банка", null=True, blank=True)
    notify_ip = models.CharField("адрес уведомления", max_length=64, blank=True)
    checked_at = models.DateTimeField("проверено в банке", null=True, blank=True)
    paid_at = models.DateTimeField("деньги получены", null=True, blank=True)
    created_at = models.DateTimeField("создана", auto_now_add=True)

    class Meta:
        verbose_name = "попытка оплаты"
        verbose_name_plural = "попытки оплаты"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["status", "created_at"])]

    def __str__(self):
        return "%s, заказ %s" % (self.get_method_display(), self.order.number)


class Refund(models.Model):
    """Возврат денег покупателю — строка журнала: сколько, как, кто и когда.

    Банк просит особого внимания к возвратам, а по закону деньги нужно вернуть
    в срок и полностью. Поэтому каждый возврат записывается отдельно, и
    записи не правят: ошиблись — суперпользователь удаляет строку (это видно
    в истории панели) и записывает заново. Право записывать возвраты —
    отдельное («Can add возврат денег»): у кого его нет, тот журнал только видит.

    По журналу сам ставится статус оплаты заказа: «Частично возвращён» или
    «Возвращён» (Order.apply_refunds). Вернуть больше, чем заплатили, и вернуть
    по неоплаченному заказу нельзя — это проверяет панель (main/admin.py).
    """

    class Method(models.TextChoices):
        CARD = "card", "На карту, с которой платили"
        SBP = "sbp", "По СБП, на счёт плательщика"
        CASH = "cash", "Наличными"
        TRANSFER = "transfer", "Переводом по реквизитам из заявления"

    class State(models.TextChoices):
        DONE = "done", "Проведён"
        PENDING = "pending", "В банке, ждём результат"     # возврат по СБП
        FAILED = "failed", "Банк не провёл"

    order = models.ForeignKey(Order, verbose_name="заказ", on_delete=models.PROTECT,
                              related_name="refunds")
    return_request = models.ForeignKey(ReturnRequest, verbose_name="заявка на возврат",
                                       on_delete=models.PROTECT, null=True, blank=True,
                                       related_name="refunds")
    amount = models.DecimalField("сумма", max_digits=10, decimal_places=2,
                                 validators=[MinValueValidator(Decimal("0.01"))])
    method = models.CharField("как вернули", max_length=20, choices=Method.choices)
    note = models.CharField("примечание", max_length=300, blank=True,
                            help_text="Например: «за вычетом пересылки 490 ₽ (п. 7.10 оферты)».")
    state = models.CharField("состояние", max_length=10, choices=State.choices,
                             default=State.DONE, editable=False)
    bank_reference = models.CharField("номер операции в банке", max_length=100, blank=True,
                                      editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="кто записал",
                                   on_delete=models.SET_NULL, null=True, blank=True,
                                   editable=False, related_name="+")
    # Логин копией: сотрудника могут удалить, а журнал должен помнить, кто это был
    created_by_name = models.CharField("кто записал", max_length=150, blank=True,
                                       editable=False)
    created_at = models.DateTimeField("когда", auto_now_add=True)

    class Meta:
        verbose_name = "возврат денег"
        verbose_name_plural = "возвраты денег"
        ordering = ("-created_at",)

    def __str__(self):
        return "%s ₽ по заказу %s" % (self.amount, self.order.number)


# --- Тексты сайта -----------------------------------------------------------------
class SiteText(models.Model):
    """Текст на странице, который заказчик правит сам.

    Какие тексты есть и что в них написано изначально — main/texts.py; строки
    заводит texts.sync() после migrate. В админке меняется только сам текст:
    ключ, страница и подпись служебные.
    """

    key = models.CharField("ключ", max_length=60, unique=True, editable=False)
    page = models.CharField("страница", max_length=20, choices=texts.СТРАНИЦЫ, editable=False)
    label = models.CharField("что это", max_length=120, editable=False)
    hint = models.CharField("подсказка", max_length=250, blank=True, editable=False)
    kind = models.CharField("вид", max_length=10, choices=texts.ВИДЫ, default=texts.LINE,
                            editable=False)
    text = models.TextField("текст", blank=True, db_collation=ПРАВИЛО,
                            help_text="Пусто — на сайте эта строка не показывается.")
    position = models.PositiveSmallIntegerField("порядок", default=0, editable=False)
    updated_at = models.DateTimeField("изменён", auto_now=True)

    class Meta:
        verbose_name = "текст сайта"
        verbose_name_plural = "тексты сайта"
        ordering = ("position",)

    def __str__(self):
        return "%s: %s" % (self.get_page_display(), self.label)

    @property
    def default(self):
        """Исходный текст — тот, что был на сайте до правок."""
        entry = texts.ИСХОДНЫЕ.get(self.key)
        return entry.default if entry else ""

    def clean(self):
        value = (self.text or "").strip()
        if self.kind != texts.TEXT:
            # Заголовок или подпись — одна строка, переносы в ней ломают вёрстку
            value = " ".join(value.split())
        предел = texts.ПРЕДЕЛ.get(self.kind, 300)
        if len(value) > предел:
            raise ValidationError({"text": "Слишком длинно: %d знаков, а помещается %d."
                                           % (len(value), предел)})
        if value and self.kind == texts.PHONE and not texts.ТЕЛЕФОН.fullmatch(value):
            raise ValidationError({"text": "Телефон — только цифры, пробелы, скобки, «+» и «-»."})
        if value and self.kind == texts.EMAIL:
            try:
                validate_email(value)
            except ValidationError:
                raise ValidationError({"text": "Проверьте адрес почты."})
        self.text = value



class TwoFactor(models.Model):
    """Второй шаг входа в панель: ключ приложения-аутентификатора сотрудника.

    После пароля панель спрашивает шестизначный код из приложения на телефоне
    (main/totp.py, main/views_two_factor.py). Украденного пароля для входа
    больше не хватает. Пока ключ не подтверждён первым верным кодом, запись
    ничего не открывает: при следующем входе сотрудник увидит QR-код заново.

    Потерял телефон — суперпользователь удаляет запись в панели (или
    manage.py reset_2fa на сервере), и при входе ключ заводится заново.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, verbose_name="сотрудник",
                                on_delete=models.CASCADE, related_name="two_factor")
    secret = models.CharField("ключ", max_length=64, editable=False)
    confirmed_at = models.DateTimeField("подключено", null=True, blank=True, editable=False)
    # Последний принятый шаг времени: код того же шага второй раз не пройдёт
    last_step = models.BigIntegerField(default=0, editable=False)
    created_at = models.DateTimeField("создан", auto_now_add=True)

    class Meta:
        verbose_name = "вход по коду"
        verbose_name_plural = "вход по коду"

    def __str__(self):
        return "Вход по коду: %s" % self.user


# --- Техническая поддержка ---------------------------------------------------------
class КатегорияОбращения(models.TextChoices):
    """Общий справочник категорий для обращений и статей базы знаний."""

    ORDER = "order", "Заказ"
    PAYMENT = "payment", "Оплата"
    DELIVERY = "delivery", "Доставка"
    RETURN = "return", "Возврат"
    PRODUCT = "product", "Товар и размеры"
    ACCOUNT = "account", "Регистрация и вход"
    SITE = "site", "Ошибка на сайте"
    OTHER = "other", "Другое"


class KnowledgeArticle(models.Model):
    """Статья базы знаний технической поддержки.

    База знаний живёт только в панели управления и покупателям не показывается.
    Статью заводят вручную или действием «создать статью» из обращения: она
    описывает типовую проблему и решение по шагам, чтобы следующее похожее
    обращение закрыть быстрее.
    """

    title = models.CharField("вопрос", max_length=200, db_collation=ПРАВИЛО)
    category = models.CharField("категория", max_length=12, choices=КатегорияОбращения.choices,
                                default=КатегорияОбращения.OTHER)
    problem = models.TextField("когда возникает", blank=True, db_collation=ПРАВИЛО)
    solution = models.TextField("решение по шагам", db_collation=ПРАВИЛО)
    keywords = models.CharField("ключевые слова", max_length=200, blank=True,
                                db_collation=ПРАВИЛО,
                                help_text="Через запятую — по ним статью находит поиск в панели.")
    is_checked = models.BooleanField("проверена", default=True,
                                     help_text="Снимите флажок, если решение устарело.")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="автор",
                               on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="+")
    created_at = models.DateTimeField("создана", auto_now_add=True)
    updated_at = models.DateTimeField("изменена", auto_now=True)

    class Meta:
        verbose_name = "статья базы знаний"
        verbose_name_plural = "база знаний"
        ordering = ("category", "title")

    def __str__(self):
        return self.title


class SupportTicket(models.Model):
    """Обращение покупателя в техническую поддержку.

    Обращение рождается из формы «Напишите нам» на сайте (или заводится
    сотрудником вручную — звонок, письмо). В панели оно проходит путь:
    новое → в работе → ждёт ответа покупателя → решено → закрыто.
    Срок ответа (due_at) зависит от приоритета: высокий — 4 часа, обычный —
    сутки, низкий — трое суток. Просроченные обращения видны в списке и в
    фильтре «Просрочены». Решение из обращения можно превратить в статью
    базы знаний одним действием.
    """

    class Status(models.TextChoices):
        NEW = "new", "Новое"
        IN_PROGRESS = "in_progress", "В работе"
        WAITING = "waiting", "Ждём ответа покупателя"
        RESOLVED = "resolved", "Решено"
        CLOSED = "closed", "Закрыто"

    class Priority(models.TextChoices):
        LOW = "low", "Низкий"
        NORMAL = "normal", "Обычный"
        HIGH = "high", "Высокий"

    class Channel(models.TextChoices):
        SITE = "site", "Форма на сайте"
        EMAIL = "email", "Почта"
        PHONE = "phone", "Телефон"
        OTHER = "other", "Другое"

    Category = КатегорияОбращения

    number = models.CharField("номер", max_length=20, unique=True, editable=False)
    created_at = models.DateTimeField("создано", auto_now_add=True)
    updated_at = models.DateTimeField("изменено", auto_now=True)
    channel = models.CharField("канал", max_length=10, choices=Channel.choices, default=Channel.SITE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="покупатель",
                             on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="support_tickets")
    order = models.ForeignKey(Order, verbose_name="заказ", on_delete=models.SET_NULL,
                              null=True, blank=True, related_name="support_tickets")
    name = models.CharField("имя заявителя", max_length=120, db_collation=ПРАВИЛО)
    email = models.EmailField("почта для ответа")
    phone = models.CharField("телефон", max_length=32, blank=True)
    category = models.CharField("категория", max_length=12, choices=КатегорияОбращения.choices,
                                default=КатегорияОбращения.OTHER)
    subject = models.CharField("тема", max_length=200, db_collation=ПРАВИЛО)
    message = models.TextField("сообщение", db_collation=ПРАВИЛО)
    status = models.CharField("статус", max_length=12, choices=Status.choices, default=Status.NEW)
    priority = models.CharField("приоритет", max_length=8, choices=Priority.choices,
                                default=Priority.NORMAL)
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="исполнитель",
                                 on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="assigned_tickets")
    due_at = models.DateTimeField("срок ответа", null=True, blank=True, editable=False)
    resolution = models.TextField("решение", blank=True, db_collation=ПРАВИЛО,
                                  help_text="Что сделали и что ответили покупателю. Из решения "
                                            "можно создать статью базы знаний.")
    article = models.ForeignKey(KnowledgeArticle, verbose_name="статья базы знаний",
                                on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="tickets")
    first_response_at = models.DateTimeField("первый ответ", null=True, blank=True,
                                             editable=False)
    closed_at = models.DateTimeField("закрыто", null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "обращение"
        verbose_name_plural = "обращения"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self):
        return "%s — %s" % (self.number, self.subject)

    @property
    def overdue(self):
        """Срок ответа вышел, а обращение ещё не решено и не закрыто."""
        if not self.due_at or self.status in (self.Status.RESOLVED, self.Status.CLOSED):
            return False
        return timezone.now() > self.due_at

    def save(self, *args, **kwargs):
        now = timezone.now()
        if not self.number:
            prefix = "ТП-" + timezone.localdate().strftime("%y%m%d") + "-"
            last = (SupportTicket.objects.filter(number__startswith=prefix)
                    .order_by("-number").values_list("number", flat=True).first())
            self.number = "%s%03d" % (prefix, int(last.split("-")[-1]) + 1 if last else 1)
        if self.due_at is None and self.created_at is None:
            self.due_at = now + timedelta(hours=СРОК_ОТВЕТА_ЧАСОВ.get(self.priority, 24))
        elif self.pk:
            old_priority = (SupportTicket.objects.filter(pk=self.pk)
                            .values_list("priority", flat=True).first())
            if old_priority and old_priority != self.priority and self.due_at is not None:
                base = self.created_at or now
                self.due_at = base + timedelta(hours=СРОК_ОТВЕТА_ЧАСОВ.get(self.priority, 24))
                if kwargs.get("update_fields") is not None:
                    kwargs["update_fields"] = {*kwargs["update_fields"], "due_at"}
        super().save(*args, **kwargs)


# Срок ответа на обращение в часах, зависит от приоритета
СРОК_ОТВЕТА_ЧАСОВ = {
    SupportTicket.Priority.HIGH: 4,
    SupportTicket.Priority.NORMAL: 24,
    SupportTicket.Priority.LOW: 72,
}
