# -*- coding: utf-8 -*-
"""
Админка каталога.

Собрана под заказчика, который заводит товары сам и не обязан разбираться
в устройстве сайта. Поэтому:

- форма товара идёт шагами в том порядке, в каком товар и описывают:
  коллекции → категория → фото → название → размеры → цена → состав →
  доставка → публикация. Таблицы фото и размеров встают прямо в свои шаги —
  это делает шаблон templates/admin/main/product/change_form.html;
- фото загружаются пачкой, порядок меняется перетаскиванием
  (static/admin/shop.js);
- размеры заполняются готовой сеткой;
- недоделанный товар на сайт не уходит: если не хватает фото, цены или
  размеров, он сохраняется черновиком с объяснением, чего не хватает.
  Работа при этом не теряется.
"""

import re
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.actions import delete_selected as django_delete_selected
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import models, transaction
from django.db.models import Count, Max, Q, Sum
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.defaultfilters import linebreaksbr
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import (РАЗМЕРНЫЕ_СЕТКИ, Address, Category, Collection, Color,
                     DeliveryMethod, KnowledgeArticle, Order, OrderItem, Product, ProductPhoto,
                     ProductSize, PaymentAttempt, ProductVideo, Profile, Refund, ReturnItem,
                     ReturnRequest, ShopSettings, SiteText, Store, SupportTicket, TwoFactor,
                     КатегорияОбращения)
from . import orders, payments
from .two_factor import notify_reset
from .validators import validate_upload


def preview(url, height=56):
    """Превью. Высота — классом из shop.css: встроенные стили запрещает CSP."""
    if not url:
        return "—"
    return format_html('<img src="{}" alt="" class="shop-thumb shop-thumb--{}">', url, height)


# --- Загрузка нескольких фото сразу ---------------------------------------------
class MultipleFileInput(forms.FileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    """Поле, в котором можно выбрать сразу много файлов.

    Каждый проверяется отдельно: и как картинка, и по весу, формату и
    размерам (main/validators.py). Ошибка в одном файле называет его по
    имени — заказчик сразу видит, какой снимок переделать.
    """

    # Больше за раз не нужно, а память и диск под одну загрузку не бесконечны
    max_files = 30

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single = super().clean
        files = data if isinstance(data, (list, tuple)) else ([data] if data else [])
        if len(files) > self.max_files:
            raise forms.ValidationError(
                "За один раз можно загрузить до %d фото, а выбрано %d. Сохраните товар "
                "и добавьте остальные следующей партией." % (self.max_files, len(files)))
        cleaned = []
        for upload in files:
            upload = single(upload, initial)
            if upload:
                validate_upload(upload)
                cleaned.append(upload)
        return cleaned


# --- Контроль версии записи -----------------------------------------------------
class СвежаяЗаписьForm(forms.ModelForm):
    """Не даёт сохранить карточку поверх чужих изменений.

    Карточка отправляет все свои поля, а не только изменённые. Если её
    открыли, а запись потом поменяли в списке или в другой вкладке, то
    сохранение вернуло бы старые статус и оплату — молча. То же при двойном
    щелчке по «Сохранить»: второй запрос записал бы устаревшую копию вместе
    со служебной отметкой «вещи возвращены на склад», и склад пополнился бы
    дважды.

    Поэтому в скрытом поле форма несёт время последнего изменения, которое
    видел человек (seen_version). При сохранении строка блокируется до конца
    запроса, и если запись с тех пор менялась — форма не сохраняется и
    просит открыть карточку заново. Повторная отправка той же страницы
    отклоняется так же: в поле остаётся старое значение.
    """

    seen_version = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["seen_version"].initial = self.version_of(self.instance.updated_at)

    @staticmethod
    def version_of(moment):
        return moment.isoformat() if moment else ""

    def lock_row(self):
        """Блокирует запись до конца запроса и возвращает время её изменения в базе."""
        return (type(self.instance).objects.select_for_update()
                .values_list("updated_at", flat=True).get(pk=self.instance.pk))

    def clean(self):
        data = super().clean()
        if self.instance.pk:
            if data.get("seen_version") != self.version_of(self.lock_row()):
                raise forms.ValidationError(
                    "Эту запись изменили после того, как вы открыли карточку: в списке, "
                    "в другой вкладке или повторным нажатием «Сохранить». Ничего не "
                    "сохранено. Откройте запись заново из списка и внесите правку ещё раз.")
        return data


class ProductForm(СвежаяЗаписьForm):
    """Карточка товара.

    Версию записи проверяет так же, как заказ: повторная отправка той же
    страницы (двойной щелчок по «Сохранить») иначе прибавила бы к остатку
    одну и ту же правку дважды — см. РазмерForm. Заказы версию товара не
    меняют (они трогают только строки размеров), поэтому заказ, пришедший,
    пока карточка открыта, сохранению не мешает.
    """

    new_photos = MultipleImageField(
        label="Загрузить фото", required=False,
        help_text="Можно выбрать до 30 файлов сразу: JPEG, PNG или WebP, до 12 МБ каждый. "
                  "Новые встанут после уже загруженных.",
    )
    size_grid = forms.ChoiceField(
        label="Заполнить размерами", required=False,
        choices=[("", "— не добавлять —")] + [(key, grid[0]) for key, grid in РАЗМЕРНЫЕ_СЕТКИ.items()],
        help_text="Добавит недостающие размеры с остатком 0 — останется вписать количество в таблице ниже.",
    )

    class Meta:
        model = Product
        fields = "__all__"

    def lock_row(self):
        # Порядок блокировок — как у оформления заказа: сначала строки размеров
        # (все разом, по id), потом товар. Наоборот нельзя: заказ держит размеры
        # и, записывая свои позиции, берёт на товар разделяемую блокировку ключа —
        # карточка и заказ ждали бы друг друга. По той же причине товар блокируем
        # без ключа (no_key): позициям заказа такая блокировка не мешает.
        # Размеры остаются заблокированными до конца сохранения — это нужно РазмерForm.
        list(ProductSize.objects.select_for_update().filter(product=self.instance)
             .order_by("pk").values_list("pk", flat=True))
        return (Product.objects.select_for_update(no_key=True)
                .values_list("updated_at", flat=True).get(pk=self.instance.pk))


# --- Таблицы внутри товара -------------------------------------------------------
class ProductPhotoInline(admin.TabularInline):
    model = ProductPhoto
    extra = 0
    fields = ("превью", "image", "alt", "position")
    readonly_fields = ("превью",)
    verbose_name = "фотография"
    verbose_name_plural = "Загруженные фотографии — первая стоит обложкой"
    classes = ("shop-photos",)

    @admin.display(description="")
    def превью(self, obj):
        if not obj.pk:
            return "—"
        return preview(obj.sources.get("thumb") or obj.image_url, 72)


class ProductVideoInline(admin.TabularInline):
    model = ProductVideo
    extra = 0
    fields = ("file", "poster", "position")
    verbose_name = "видео"
    verbose_name_plural = "Видео — на странице товара идёт сразу после обложки"
    classes = ("shop-videos",)


class РазмерForm(forms.ModelForm):
    """Строка «размер — остаток» в карточке товара.

    Остаток меняется не только здесь: его уменьшают заказы и возвращают отмены
    и возвраты. Карточка могла быть открыта час, и число в поле — то, что было
    при открытии. Если записать его как есть, заказ, пришедший за это время,
    пропал бы из остатков, и сайт продал бы вещь, которой нет.

    Поэтому в скрытом поле запоминаем число, которое показали, и к остатку из
    базы применяем разницу: показали 10, заказ сделал 8, заказчица вписала 15
    (привезли пять) — записываем 13. Ничего не меняла — остаётся 8.
    """

    shown_stock = forms.IntegerField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = ProductSize
        fields = ("label", "stock", "position")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stock_note = None
        if self.instance.pk:
            self.fields["shown_stock"].initial = self.instance.stock

    def clean(self):
        data = super().clean()
        показано, новое = data.get("shown_stock"), data.get("stock")
        if self.instance.pk and показано is not None and новое is not None:
            # Строки уже заблокированы в ProductForm.clean
            сейчас = (ProductSize.objects.filter(pk=self.instance.pk)
                      .values_list("stock", flat=True).first())
            if сейчас is not None and сейчас != показано:
                итог = max(0, сейчас + (новое - показано))
                if новое != показано:
                    self.stock_note = (data.get("label") or self.instance.label,
                                       показано, сейчас, новое, итог)
                data["stock"] = итог
        return data


class ProductSizeInline(admin.TabularInline):
    model = ProductSize
    form = РазмерForm
    extra = 0
    fields = ("label", "stock", "position", "shown_stock")
    verbose_name = "размер"
    verbose_name_plural = "Размеры и остатки"
    classes = ("shop-sizes",)


# --- Товар -----------------------------------------------------------------------
ШАГИ = (
    ("1. Коллекции", ("collections",),
     "В каких разделах сайта показывать товар. Можно отметить несколько сразу — "
     "например, «Новинки» и «Женское»."),
    ("2. Категория", ("category",),
     "Что это за вещь. Нужной категории нет — нажмите «＋» справа от списка "
     "и создайте её, не уходя со страницы."),
    ("3. Фотографии и видео", ("new_photos",),
     "Первое фото — обложка карточки, остальные открываются слайдером. "
     "Порядок меняется перетаскиванием за значок ⠿ в таблице. Видео — "
     "в таблице ниже, кнопкой «Добавить ещё видео»."),
    ("4. Название и описание", ("name", "description", "slug", "article"),
     "Адрес на сайте и артикул заполнятся сами — трогать их не нужно."),
    ("5. Размеры и остатки", ("size_grid",),
     "Выберите сетку — появятся строки размеров. Остаётся вписать, сколько штук в наличии."),
    ("6. Цена", ("price", "old_price"), None),
    ("7. Состав и уход", ("care",), None),
    ("8. Доставка и возврат", ("delivery_returns",), None),
    ("9. Цвет и материал", ("color", "material"),
     "Нужны для фильтров на сайте. Можно заполнить позже."),
    ("10. Публикация", ("is_published", "position", "seen_version"),
     "Товар без фото, цены или размеров сохранится черновиком — админка подскажет, чего не хватает."),
)


# После какого шага встаёт какая таблица. Шаблон формы ищет эти классы, а не
# заголовки: переименуете шаг — таблица с места не съедет.
ТАБЛИЦЫ_ШАГОВ = {"3.": "shop-step-photos", "5.": "shop-step-sizes"}


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductForm
    inlines = [ProductPhotoInline, ProductVideoInline, ProductSizeInline]
    save_on_top = True
    list_per_page = 50

    list_display = ("обложка", "name", "article", "цена", "category",
                    "коллекции", "остаток", "is_published")
    list_display_links = ("обложка", "name")
    list_editable = ("is_published",)
    list_filter = ("is_published", "collections", "category", "color")
    search_fields = ("name", "article", "slug")
    prepopulated_fields = {"slug": ("name",)}
    actions = ["создать_копию", "опубликовать", "снять_с_публикации", "delete_selected"]

    def has_delete_permission(self, request, obj=None):
        """Удалить можно товар, который ни разу не покупали.

        Проданный хранится ради истории заказов — его снимают с публикации.
        Опубликованный, но не проданный удалить можно сразу: ссылка на него
        перестанет открываться так же, как у снятого с публикации.
        """
        if not super().has_delete_permission(request, obj):
            return False
        if obj is None:
            return True
        return not obj.order_items.exists()

    @admin.action(description="Удалить выбранные товары", permissions=["delete"])
    def delete_selected(self, request, queryset):
        """«Удалить выбранные» из списка товаров.

        Стандартное действие Django проверяет права без товара и удалило бы и
        проданные. Это — то же самое, но проданные отсеивает и называет.
        Имя то же, что у стандартного: страница подтверждения Django
        отправляет именно его, и на подтверждение попадаем снова сюда.
        """
        проданные = queryset.filter(order_items__isnull=False).distinct()
        names = list(проданные.values_list("name", flat=True))
        if names:
            self.message_user(
                request,
                "Не удаляются — по ним есть заказы, история заказов должна сохраниться: "
                "%s. Их можно снять с публикации." % ", ".join(names),
                messages.WARNING,
            )
        можно = queryset.exclude(pk__in=проданные.values("pk"))
        if not можно.exists():
            return None
        return django_delete_selected(self, request, можно)

    class Media:
        css = {"all": ("admin/shop.css",)}
        js = ("admin/shop.js",)

    def get_fieldsets(self, request, obj=None):
        общий = ShopSettings.get().delivery_returns
        fieldsets = []
        for title, fields, description in ШАГИ:
            if title.startswith("8."):
                description = format_html(
                    "Пусто — покажется общий текст для всех товаров. Сейчас он такой:"
                    '<blockquote class="shop-shared">{}</blockquote>',
                    linebreaksbr(общий),
                )
            options = {"fields": fields}
            if description:
                options["description"] = description
            for prefix, css_class in ТАБЛИЦЫ_ШАГОВ.items():
                if title.startswith(prefix):
                    options["classes"] = (css_class,)
            fieldsets.append((title, options))
        return fieldsets

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "collections":
            kwargs["widget"] = forms.CheckboxSelectMultiple
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def get_queryset(self, request):
        return (super().get_queryset(request)
                .select_related("category")
                .prefetch_related("collections", "photos", "videos", "sizes"))

    def view_on_site(self, obj):
        # Черновик на сайте не открывается (404), поэтому кнопка «Смотреть на
        # сайте» есть только у опубликованного товара
        return obj.get_absolute_url() if obj.is_published else None

    def save_related(self, request, form, formsets, change):
        """После самого товара: новые фото, размерная сетка, проверка публикации.

        Здесь, а не в форме: фото и размеры сохраняются после товара, и
        только теперь видно, есть ли они на самом деле.
        """
        super().save_related(request, form, formsets, change)
        product = form.instance
        data = getattr(form, "cleaned_data", {})

        for formset in formsets:
            for строка in formset.forms:
                note = getattr(строка, "stock_note", None)
                if note:
                    self.message_user(
                        request,
                        "Размер %s: пока карточка была открыта, остаток изменился с %d до %d "
                        "(заказ или возврат). Вашу правку (%d → %d) применили к новому числу: "
                        "записано %d." % (note[0], note[1], note[2], note[1], note[3], note[4]),
                        messages.WARNING)

        uploads = data.get("new_photos") or []
        if uploads:
            last = product.photos.aggregate(m=Max("position"))["m"] or 0
            for n, upload in enumerate(uploads, start=1):
                ProductPhoto.objects.create(product=product, image=upload, position=last + n)

        grid = data.get("size_grid")
        if grid in РАЗМЕРНЫЕ_СЕТКИ:
            есть = set(product.sizes.values_list("label", flat=True))
            last = product.sizes.aggregate(m=Max("position"))["m"] or 0
            новые = [label for label in РАЗМЕРНЫЕ_СЕТКИ[grid][1] if label not in есть]
            ProductSize.objects.bulk_create([
                ProductSize(product=product, label=label, stock=0, position=last + n)
                for n, label in enumerate(новые, start=1)
            ])

        wanted = data.get("is_published", product.is_published)
        if not wanted:
            return

        # Товар перечитываем. У form.instance фото и размеры загружены заранее
        # (get_queryset → prefetch_related), ещё до сохранения таблиц, и
        # проверка по ним видела то, что было, а не то, что стало: черновик с
        # только что загруженными фото не публиковался с первого раза, а
        # товар, у которого разом удалили все фото, оставался на сайте.
        свежий = Product.objects.get(pk=product.pk)
        problems = свежий.publish_problems()
        if problems:
            Product.objects.filter(pk=product.pk).update(is_published=False)
            product.is_published = False
            self.message_user(
                request,
                "«%s» сохранён как черновик: %s. Добавьте недостающее и снова "
                "отметьте «опубликован»." % (product.name, ", ".join(problems)),
                messages.WARNING,
            )
        elif not свежий.in_stock:
            self.message_user(
                request,
                "«%s» опубликован, но у всех размеров остаток 0 — на сайте будет "
                "«нет в наличии»." % product.name,
                messages.WARNING,
            )

    # --- Колонки списка ---------------------------------------------------------
    @admin.display(description="")
    def обложка(self, obj):
        cover = obj.cover
        return preview(cover.sources.get("thumb") or cover.image_url, 48) if cover else "—"

    @admin.display(description="цена", ordering="price")
    def цена(self, obj):
        if obj.price is None:
            return "—"
        if obj.has_discount:
            return format_html('<b>{} ₽</b> <s class="shop-muted">{} ₽</s>',
                               int(obj.price), int(obj.old_price))
        return "%d ₽" % obj.price

    @admin.display(description="коллекции")
    def коллекции(self, obj):
        return ", ".join(c.name for c in obj.collections.all()) or "—"

    @admin.display(description="в наличии")
    def остаток(self, obj):
        sizes = list(obj.sizes.all())
        if not sizes:
            return "—"
        total = sum(s.stock for s in sizes)
        if total == 0:
            return format_html('<span class="shop-alert">{}</span>', "нет")
        return "%d шт." % total

    # --- Действия над отмеченными ---------------------------------------------
    @admin.action(description="Создать копию (черновиком, без фото)", permissions=["add"])
    def создать_копию(self, request, queryset):
        копии = []
        for src in queryset.prefetch_related("collections", "sizes"):
            copy = Product.objects.create(
                category=src.category, name="%s (копия)" % src.name,
                description=src.description, price=src.price, old_price=src.old_price,
                care=src.care, delivery_returns=src.delivery_returns,
                color=src.color, material=src.material, position=src.position,
                is_published=False,
            )
            copy.collections.set(src.collections.all())
            # Остаток обнуляем: у вещи в другом цвете своё количество
            ProductSize.objects.bulk_create([
                ProductSize(product=copy, label=s.label, stock=0, position=s.position)
                for s in src.sizes.all()
            ])
            копии.append(copy)

        if len(копии) == 1:
            self.message_user(request, "Копия создана. Поменяйте название, загрузите фото и впишите остатки.")
            return HttpResponseRedirect(reverse("admin:main_product_change", args=[копии[0].pk]))
        self.message_user(request, "Создано копий: %d. Все — черновики без фото, остатки обнулены." % len(копии))

    @admin.action(description="Опубликовать", permissions=["change"])
    def опубликовать(self, request, queryset):
        готово, отложено = 0, []
        for product in queryset.prefetch_related("photos", "sizes"):
            problems = product.publish_problems()
            if problems:
                отложено.append("«%s» — %s" % (product.name, ", ".join(problems)))
            elif not product.is_published:
                product.is_published = True
                product.save(update_fields=["is_published", "updated_at"])
                готово += 1
        if готово:
            self.message_user(request, "Опубликовано: %d." % готово)
        if отложено:
            self.message_user(request, "Не опубликованы: " + "; ".join(отложено), messages.WARNING)

    @admin.action(description="Снять с публикации", permissions=["change"])
    def снять_с_публикации(self, request, queryset):
        n = queryset.update(is_published=False)
        self.message_user(request, "Снято с публикации: %d. На сайте их больше не видно." % n)


# --- Справочники -----------------------------------------------------------------
class СчётчикТоваров:
    """Колонка «товаров» без отдельного запроса на каждую строку."""

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(products_count=Count("products", distinct=True))

    @admin.display(description="товаров", ordering="products_count")
    def товаров(self, obj):
        return obj.products_count


@admin.register(Category)
class CategoryAdmin(СчётчикТоваров, admin.ModelAdmin):
    list_display = ("name", "slug", "товаров", "position")
    list_editable = ("position",)
    fields = ("name", "slug", "position")
    prepopulated_fields = {"slug": ("name",)}
    search_fields = ("name",)


@admin.register(Collection)
class CollectionAdmin(СчётчикТоваров, admin.ModelAdmin):
    list_display = ("name", "slug", "товаров", "show_in_menu", "position")
    list_editable = ("show_in_menu", "position")
    prepopulated_fields = {"slug": ("name",)}
    fieldsets = (
        (None, {"fields": ("name", "slug", "position", "show_in_menu")}),
        ("Страница коллекции на сайте", {"fields": ("title", "eyebrow", "banner")}),
    )

    # Код — это адрес страницы (/c/women/). По нему же собраны блоки главной и
    # ролики коллекций, на него ведут сохранённые у людей ссылки. Поэтому у
    # уже созданной коллекции он только для чтения.
    def get_readonly_fields(self, request, obj=None):
        return ("slug",) if obj is not None else ()

    def get_prepopulated_fields(self, request, obj=None):
        return {} if obj is not None else self.prepopulated_fields


@admin.register(Color)
class ColorAdmin(СчётчикТоваров, admin.ModelAdmin):
    list_display = ("образец", "name", "slug", "товаров", "position")
    list_editable = ("position",)
    prepopulated_fields = {"slug": ("name",)}

    @admin.display(description="образец")
    def образец(self, obj):
        # Модель проверяет цвет, но запись могла попасть в базу и в обход
        # формы — поэтому в разметку всё равно пускаем только #rrggbb.
        # SVG с fill, а не span со style: встроенные стили запрещает CSP.
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", obj.hex or ""):
            return "—"
        return format_html(
            '<svg class="shop-swatch" width="22" height="22" viewBox="0 0 22 22" '
            'aria-hidden="true"><rect x="0.5" y="0.5" width="21" height="21" rx="4" '
            'fill="{}"/></svg>', obj.hex)


@admin.register(DeliveryMethod)
class DeliveryMethodAdmin(admin.ModelAdmin):
    """Цены и сроки доставки. Цену и «бесплатно от» можно менять прямо в списке."""

    list_display = ("name", "kind", "price", "free_from", "note", "is_active", "position")
    list_editable = ("price", "free_from", "is_active", "position")
    list_filter = ("is_active", "kind")
    fields = ("name", "kind", "price", "free_from", "note", "is_active", "position")


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    """Офис: адрес на странице «Офис», в «Контактах», при самовывозе и точка на карте."""

    list_display = ("name", "address", "metro", "hours", "position")
    list_editable = ("position",)
    search_fields = ("name", "address", "metro")
    fieldsets = (
        (None, {"fields": ("name", "address", "metro", "hours", "note", "position")}),
        ("Точка на карте", {
            "fields": ("latitude", "longitude"),
            "description": "В Яндекс Картах: правый клик по зданию → «Что здесь?» → "
                           "первое число — широта, второе — долгота.",
        }),
    )


# --- Тексты сайта ------------------------------------------------------------------
@admin.register(SiteText)
class SiteTextAdmin(admin.ModelAdmin):
    """Тексты страниц. Правятся прямо в списке: выберите страницу справа,
    исправьте тексты и нажмите «Сохранить» внизу."""

    list_display = ("label", "page", "text", "подсказка")
    list_display_links = ("label",)
    list_editable = ("text",)
    list_filter = ("page",)
    search_fields = ("label", "text")
    list_per_page = 60
    ordering = ("position",)
    actions = ("вернуть_исходный",)
    readonly_fields = ("page", "label", "подсказка", "исходный", "updated_at")
    fields = ("page", "label", "подсказка", "text", "исходный", "updated_at")
    formfield_overrides = {
        models.TextField: {"widget": forms.Textarea(attrs={"rows": 3, "cols": 72})},
    }

    def has_add_permission(self, request):
        # Какие тексты есть на сайте, решает сам сайт (main/texts.py)
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="где это и как заполнять")
    def подсказка(self, obj):
        return obj.hint or "—"

    @admin.display(description="исходный текст")
    def исходный(self, obj):
        return obj.default or "— (изначально пусто)"

    @admin.action(description="Вернуть исходный текст", permissions=["change"])
    def вернуть_исходный(self, request, queryset):
        n = 0
        for row in queryset:
            if row.text != row.default:
                row.text = row.default
                row.save(update_fields=["text", "updated_at"])
                n += 1
        self.message_user(request, "Возвращён исходный текст: %d." % n)


@admin.register(ShopSettings)
class ShopSettingsAdmin(admin.ModelAdmin):
    """Одна запись — поэтому вместо списка сразу открывается форма."""

    fieldsets = (
        ("Доставка и возврат", {
            "fields": ("delivery_returns", "return_days"),
            "description": "Цены и сроки доставки — в разделе «Способы доставки».",
        }),
        ("Уведомления", {"fields": ("orders_email",)}),
        ("Оплата", {
            "fields": ("on_delivery_mode", "invoice_enabled", "payment_hold_minutes"),
            "description": "Какие способы оплаты видит покупатель. Оплату картой и через СБП "
                           "включают на сервере (PAYMENTS.md). Меняете способы — проверьте "
                           "«Тексты сайта» → «Доставка и оплата» и оферту.",
        }),
        ("Чеки при оплате онлайн", {"fields": ("taxation", "vat")}),
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied
        obj = ShopSettings.get()
        return HttpResponseRedirect(reverse("admin:main_shopsettings_change", args=[obj.pk]))


# --- Пользователи ------------------------------------------------------------------
class ProfileInline(admin.StackedInline):
    """Телефон и день рождения — прямо на странице пользователя."""

    model = Profile
    can_delete = False
    fields = ("phone", "birthday")
    verbose_name_plural = "профиль покупателя"


# Стандартная страница пользователя плюс профиль. Пользователей регистрирует
# django.contrib.auth: он стоит в INSTALLED_APPS раньше main, поэтому здесь его
# регистрацию можно заменить своей.
admin.site.unregister(User)


class AddressInline(admin.TabularInline):
    """Адреса доставки покупателя — для справки при разборе заказа."""

    model = Address
    extra = 0
    fields = ("title", "city", "street", "building", "flat", "is_default")


class ЗаказПокупателяInline(admin.TabularInline):
    """Заказы покупателя и их статусы. Только смотреть: правят их в карточке заказа."""

    model = Order
    fk_name = "user"
    extra = 0
    can_delete = False
    verbose_name_plural = "заказы покупателя"
    fields = ("заказ", "created_at", "сумма", "status", "payment", "payment_status")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm("main.view_order")

    @admin.display(description="номер")
    def заказ(self, obj):
        return format_html('<a href="{}">{}</a>',
                           reverse("admin:main_order_change", args=[obj.pk]), obj.number)

    @admin.display(description="сумма")
    def сумма(self, obj):
        return рубли(obj.total)


@admin.register(User)
class ShopUserAdmin(UserAdmin):
    inlines = (ProfileInline, AddressInline, ЗаказПокупателяInline)
    list_display = ("username", "email", "first_name", "last_name", "is_staff", "date_joined",
                    "заказы")

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(заказов=Count("orders"))

    @admin.display(description="заказы", ordering="заказов")
    def заказы(self, obj):
        if not obj.заказов:
            return "—"
        адрес = "%s?user__id__exact=%d" % (reverse("admin:main_order_changelist"), obj.pk)
        return format_html('<a href="{}">{}</a>', адрес, obj.заказов)


# --- Заказы ------------------------------------------------------------------------
def рубли(сумма):
    """«1000 ₽», а если есть копейки — «966,67 ₽»: в деньгах к возврату их терять нельзя."""
    сумма = Decimal(сумма)
    if сумма == сумма.to_integral_value():
        return "%d ₽" % сумма
    return ("%.2f ₽" % сумма).replace(".", ",")


class ВозвратForm(СвежаяЗаписьForm):
    """Заявка на возврат: тот же контроль версии плюс проверка склада."""

    def lock_row(self):
        # Порядок блокировок общий со складом (main/orders.py): заказ → заявка → размеры
        Order.objects.select_for_update().only("pk").get(pk=self.instance.order_id)
        return super().lock_row()

    def clean(self):
        data = super().clean()
        заявка, статус = self.instance, data.get("status")
        if (статус == ReturnRequest.Status.REFUNDED and "status" in self.changed_data
                and not заявка.refunds.exists() and not вписан_возврат(self.data)):
            self.add_error("status", "Сначала запишите, сколько и как вернули, в таблице "
                                     "«Возвраты денег» внизу — затем ставьте этот статус.")
        у_магазина = (ReturnRequest.Status.RECEIVED, ReturnRequest.Status.REFUNDED)
        if заявка.pk and статус and статус not in у_магазина and заявка.stock_returned:
            # Вещь приняли и вернули на полку, а её уже купили снова: снимать с
            # остатков нечего, и вернуть покупателю тоже нечего
            нехватка = orders.take_back_shortage(заявка)
            if нехватка:
                raise forms.ValidationError(
                    "Статус нельзя сменить: вещь из этой заявки уже вернулась на склад и "
                    "снова продана (%s). Заявка остаётся принятой — верните покупателю деньги."
                    % "; ".join("«%s», размер %s: нужно %d, на складе %d" % строка
                                for строка in нехватка))
        return data


class ЗаказForm(СвежаяЗаписьForm):
    """Карточка заказа: контроль версии плюс правило для статуса оплаты.

    «Частично возвращён» и «Возвращён» руками не ставятся — их ставит журнал
    возвратов денег (Order.apply_refunds). И если возвраты уже записаны, статус
    оплаты руками не меняют: он разошёлся бы с журналом.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "delivery_proof" in self.fields:
            # Окно выбора файла сразу показывает только подходящие: фото и PDF
            self.fields["delivery_proof"].widget.attrs["accept"] = (
                "image/jpeg,image/png,image/webp,application/pdf")

    def clean(self):
        data = super().clean()
        заказ = self.instance
        if заказ.pk and "payment_status" in self.changed_data:
            новый = data.get("payment_status")
            if (новый in (Order.PaymentStatus.PARTIAL, Order.PaymentStatus.REFUNDED)
                    or заказ.refunds.exists()):
                self.add_error("payment_status",
                               "Этот статус ставится сам, когда вы записываете возврат денег "
                               "в таблице «Возвраты денег» внизу карточки.")
        return data


def вписан_возврат(data):
    """Есть ли в отправленной форме новая строка «Возвраты денег» с суммой."""
    try:
        всего = int(data.get("refunds-TOTAL_FORMS") or 0)
        было = int(data.get("refunds-INITIAL_FORMS") or 0)
    except (TypeError, ValueError):
        return False
    return any((data.get("refunds-%d-amount" % i) or "").strip() for i in range(было, всего))


class ВозвратыДенегFormSet(forms.BaseInlineFormSet):
    """Новые строки журнала: заказ оплачен, и больше, чем заплатили, не вернуть.

    Заказ к этому моменту заблокирован формой карточки (lock_row): две вкладки,
    вписавшие по полной сумме одновременно, не пройдут обе.
    """

    def заказ(self):
        return self.instance if isinstance(self.instance, Order) else self.instance.order

    def clean(self):
        super().clean()
        новые = [f for f in self.forms
                 if f.instance.pk is None and f.has_changed()
                 and getattr(f, "cleaned_data", None) and f.cleaned_data.get("amount")]
        if not новые:
            return
        заказ = self.заказ()
        # В карточке заказа статус берём из формы: оплату могли отметить тут же
        статус = (self.instance.payment_status if isinstance(self.instance, Order)
                  else Order.objects.values_list("payment_status", flat=True).get(pk=заказ.pk))
        if статус == Order.PaymentStatus.REFUNDED:
            raise forms.ValidationError("Деньги по этому заказу уже возвращены полностью.")
        if статус not in (Order.PaymentStatus.PAID, Order.PaymentStatus.PARTIAL):
            raise forms.ValidationError(
                "Заказ не отмечен оплаченным — возвращать нечего. Если покупатель заплатил "
                "при получении, сначала отметьте оплату.")
        уже = заказ.refunded
        сейчас = sum(f.cleaned_data["amount"] for f in новые)
        if уже + сейчас > заказ.total:
            raise forms.ValidationError(
                "Нельзя вернуть больше, чем заплатили: заказ на %s, уже вернули %s, "
                "сейчас вписано %s." % (рубли(заказ.total), рубли(уже), рубли(сейчас)))


class ВозвратДенегInline(admin.TabularInline):
    """Журнал возвратов денег по заказу. Записать может только тот, у кого есть
    право «возвращать деньги» (Can add возврат денег); записи не правят и не удаляют."""

    model = Refund
    formset = ВозвратыДенегFormSet
    fk_name = "order"
    extra = 0
    can_delete = False
    fields = ("created_at", "amount", "method", "note", "state", "return_request",
              "created_by_name")
    readonly_fields = ("created_at", "state", "return_request", "created_by_name")

    def has_add_permission(self, request, obj=None):
        # Оплачено через банк — возврат идёт кнопкой «Вернуть деньги через банк»:
        # простая запись здесь ничего не вернула бы покупателю
        заказ = obj.order if isinstance(obj, ReturnRequest) else obj
        if заказ is not None and заказ.paid_attempt is not None:
            return False
        return request.user.has_perm("main.add_refund")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm("main.view_refund") or request.user.has_perm("main.add_refund")


class ВозвратДенегПоЗаявкеInline(ВозвратДенегInline):
    fk_name = "return_request"
    fields = ("created_at", "amount", "method", "note", "state", "created_by_name")
    readonly_fields = ("created_at", "state", "created_by_name")


def ссылка_возврата(заказ, заявка=None):
    """Кнопка на страницу возврата через банк, если заказ оплачен через него."""
    if not заказ.pk or заказ.paid_attempt is None:
        return "—"
    адрес = reverse("admin:main_order_bank_refund", args=[заказ.pk])
    if заявка is not None:
        адрес += "?return_request=%d" % заявка.pk
    return format_html('<a class="button" href="{}">Вернуть деньги через банк</a>', адрес)


def сохранить_возвраты(request, formset, заказ):
    """Записывает новые строки журнала: заказ, кто записал. Возвращает, были ли новые."""
    новые = False
    for запись in formset.save(commit=False):
        if запись.pk is None:
            запись.order = заказ
            запись.created_by = request.user
            запись.created_by_name = request.user.get_username()
            запись.save()
            новые = True
    return новые


class ПопыткаОплатыInline(admin.TabularInline):
    """История оплаты через банк: только смотреть, правит её сам сайт (main/payments.py)."""

    model = PaymentAttempt
    extra = 0
    can_delete = False
    fields = ("created_at", "method", "сумма", "status", "bank_status", "auth_code", "rrn",
              "notified_at", "ticket")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm("main.view_order")

    @admin.display(description="сумма")
    def сумма(self, obj):
        return рубли(Decimal(obj.amount) / 100)


class OrderItemInline(admin.TabularInline):
    """Состав заказа — как купили. Задним числом его не меняют: сумма и
    списанные остатки разошлись бы с тем, на что человек согласился."""

    model = OrderItem
    extra = 0
    can_delete = False
    fields = ("product_name", "article", "size", "price", "quantity", "сумма")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="сумма")
    def сумма(self, obj):
        return "%d ₽" % obj.subtotal


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    """Заказы с сайта. Создаются только на сайте; здесь меняют статус и отмечают оплату."""

    form = ЗаказForm
    list_display = ("number", "created_at", "покупатель", "phone", "delivery_name", "сумма",
                    "payment_status", "status", "вручение")
    list_filter = ("status", "payment_status", "payment", "delivery_method", "created_at")
    search_fields = ("number", "first_name", "last_name", "phone", "email")
    date_hierarchy = "created_at"
    list_select_related = ("user",)
    inlines = (OrderItemInline, ПопыткаОплатыInline, ВозвратДенегInline)
    readonly_fields = ("number", "created_at", "done_at", "updated_at", "total", "shipping",
                       "paid_at", "user", "delivery_name", "delivery_method", "payment",
                       "возвращено", "через_банк")
    fieldsets = (
        (None, {"fields": ("number", "status", "created_at", "done_at", "total",
                           "seen_version"),
                "description": "Отмена окончательная: вещи возвращаются на склад, "
                               "а заказ в работу уже не вернуть — нужен новый."}),
        ("Покупатель", {
            "fields": ("user", "first_name", "last_name", "phone", "email"),
            "description": "Персональные данные по 152-ФЗ: не выгружайте их за пределы "
                           "рабочих задач.",
        }),
        ("Доставка", {"fields": ("delivery_name", "delivery_method", "shipping", "store",
                                 "address", "comment", "delivery_proof")}),
        ("Оплата", {"fields": ("payment", "payment_status", "payment_reference", "paid_at",
                               "возвращено", "через_банк"),
                    "description": "Вернули деньги — запишите это в таблице «Возвраты денег» "
                                   "внизу: статус оплаты сменится сам. Заказ оплачен через "
                                   "банк — возвращайте кнопкой «Вернуть деньги через банк»."}),
    )
    actions = ("подтвердить", "отправить", "выполнить", "отметить_оплату")

    def has_add_permission(self, request):
        # Заказ без корзины, остатков и цены доставки — не заказ
        return False

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj is not None and obj.status == Order.Status.CANCELLED:
            fields = (*fields, "status")
        return fields

    def save_model(self, request, obj, form, change):
        отменяют = (obj.status == Order.Status.CANCELLED
                    and getattr(obj, "_status_in_db", None) != Order.Status.CANCELLED)
        if "payment_status" in form.changed_data:
            # Дата оплаты ведётся сама — как у действия «Отметить оплаченными».
            # «Возвращён» дату не трогает: заказ был оплачен в тот день.
            if obj.payment_status == Order.PaymentStatus.PAID:
                obj.paid_at = obj.paid_at or timezone.now()
            elif obj.payment_status in (Order.PaymentStatus.PENDING,
                                        Order.PaymentStatus.FAILED):
                obj.paid_at = None
        прежний_документ = (Order.objects.filter(pk=obj.pk)
                            .values_list("delivery_proof", flat=True).first() if change else "")
        super().save_model(request, obj, form, change)
        if прежний_документ and прежний_документ != obj.delivery_proof.name:
            # Заменили или убрали документ о вручении — старый файл не храним
            storage = obj.delivery_proof.storage
            transaction.on_commit(lambda: storage.delete(прежний_документ))
        if отменяют:
            # Незавершённую оплату в банке закрываем: иначе по отменённому заказу
            # ещё можно заплатить
            transaction.on_commit(lambda: payments.forbid_pending(obj))
        if отменяют and obj.payment_status in (Order.PaymentStatus.PAID,
                                               Order.PaymentStatus.PARTIAL):
            self.message_user(
                request,
                "Заказ %s был оплачен — верните деньги покупателю и запишите возврат в "
                "таблице «Возвраты денег»: статус оплаты сменится сам." % obj.number,
                messages.WARNING)

    def save_formset(self, request, form, formset, change):
        if formset.model is Refund:
            if сохранить_возвраты(request, formset, form.instance):
                form.instance.apply_refunds()
            return
        super().save_formset(request, form, formset, change)

    @admin.display(description="возвращено")
    def возвращено(self, obj):
        вернули = obj.refunded if obj.pk else 0
        return "%s из %s" % (рубли(вернули), рубли(obj.total)) if вернули else "—"

    @admin.display(description="вручение", boolean=True)
    def вручение(self, obj):
        return bool(obj.delivery_proof)

    @admin.display(description="возврат через банк")
    def через_банк(self, obj):
        return ссылка_возврата(obj)

    def get_urls(self):
        return [path("<int:pk>/bank-refund/", self.admin_site.admin_view(self.bank_refund),
                     name="main_order_bank_refund"), *super().get_urls()]

    def bank_refund(self, request, pk):
        """Возврат через банк: отдельная страница, а не строка таблицы в карточке.

        Запрос к банку необратим. В общей форме карточки он шёл бы вперемешку
        с остальными полями: что-то не сохранилось — а деньги уже ушли.
        """
        if not request.user.has_perm("main.add_refund"):
            raise PermissionDenied
        order = get_object_or_404(Order, pk=pk)
        карточка = reverse("admin:main_order_change", args=[order.pk])
        if order.paid_attempt is None:
            self.message_user(request, "Этот заказ оплачен не через банк на сайте.",
                              messages.ERROR)
            return HttpResponseRedirect(карточка)
        заявка = payments.return_request_of(
            request.POST.get("return_request") or request.GET.get("return_request"), order)
        остаток = order.total - order.refunded
        сумма = request.POST.get("amount") or str(min(заявка.amount, остаток) if заявка else остаток)
        if request.method == "POST":
            try:
                значение = Decimal(сумма.replace(",", ".").strip())
                if not значение.is_finite() or значение != значение.quantize(Decimal("0.01")):
                    raise InvalidOperation
            except InvalidOperation:
                self.message_user(request, "Сумма — число, например 1500 или 1500,50.",
                                  messages.ERROR)
            else:
                # Вторая отправка той же страницы (двойной щелчок) деньги дважды не вернёт
                if request.POST.get("seen") != order.updated_at.isoformat():
                    self.message_user(request, "Заказ изменился, проверьте сумму и повторите.",
                                      messages.ERROR)
                else:
                    try:
                        payments.refund(order, значение, user=request.user, return_request=заявка,
                                        note=request.POST.get("note", "")[:300])
                    except payments.PayError as error:
                        self.message_user(request, str(error), messages.ERROR)
                    else:
                        self.message_user(request, "Банк принял возврат %s." % рубли(значение),
                                          messages.SUCCESS)
                        if заявка:
                            return HttpResponseRedirect(reverse(
                                "admin:main_returnrequest_change", args=[заявка.pk]))
                        return HttpResponseRedirect(карточка)
            order.refresh_from_db()
        context = dict(self.admin_site.each_context(request),
                       title="Возврат денег через банк", order=order, заявка=заявка,
                       вернули=рубли(order.refunded), остаток=рубли(order.total - order.refunded),
                       сумма=сумма, opts=self.model._meta, карточка=карточка,
                       note=request.POST.get("note", ""), seen=order.updated_at.isoformat())
        return TemplateResponse(request, "admin/main/order/bank_refund.html", context)

    @admin.display(description="покупатель")
    def покупатель(self, obj):
        return ("%s %s" % (obj.first_name, obj.last_name)).strip()

    @admin.display(description="сумма", ordering="total")
    def сумма(self, obj):
        return "%d ₽" % obj.total

    def _статус(self, request, queryset, status, text):
        # По одному, а не одним запросом: «выполнен» ставит дату получения
        # (Order.save), «отменён» возвращает вещи на склад (main/orders.py), а
        # массовое обновление ни того, ни другого не сделает
        n = 0
        with transaction.atomic():
            # По порядку id, а не списка: два человека с по-разному
            # отсортированными списками иначе блокировали бы заказы навстречу
            for pk in list(queryset.order_by("pk").values_list("pk", flat=True)):
                # Строку блокируем и читаем заново: пока список был открыт,
                # заказ могли отменить в карточке. Отменённые не трогаем:
                # отмена окончательная (Order.save)
                order = Order.objects.select_for_update().get(pk=pk)
                if order.status not in (status, Order.Status.CANCELLED):
                    order.status = status
                    order.save(update_fields=["status", "updated_at"])
                    n += 1
        self.message_user(request, "%s: %d" % (text, n))

    @admin.action(description="Подтвердить", permissions=["change"])
    def подтвердить(self, request, queryset):
        self._статус(request, queryset, Order.Status.CONFIRMED, "Подтверждено заказов")

    @admin.action(description="Отметить отправленными", permissions=["change"])
    def отправить(self, request, queryset):
        self._статус(request, queryset, Order.Status.SHIPPED, "Отправлено заказов")

    @admin.action(description="Отметить выполненными", permissions=["change"])
    def выполнить(self, request, queryset):
        self._статус(request, queryset, Order.Status.DONE, "Выполнено заказов")

    @admin.action(description="Отметить оплаченными", permissions=["change"])
    def отметить_оплату(self, request, queryset):
        n = 0
        with transaction.atomic():
            for pk in list(queryset.order_by("pk").values_list("pk", flat=True)):
                if Order.objects.select_for_update().get(pk=pk).mark_paid():
                    n += 1
        self.message_user(request, "Отмечено оплаченными: %d" % n)


# --- Возвраты -----------------------------------------------------------------------
class ReturnItemInline(admin.TabularInline):
    """Что именно возвращают. Состав заявки задаёт покупатель, здесь он только виден."""

    model = ReturnItem
    extra = 0
    can_delete = False
    fields = ("order_item", "quantity", "сумма")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="сумма")
    def сумма(self, obj):
        return рубли(obj.subtotal)


class ПросрочкаФильтр(admin.SimpleListFilter):
    """Заявки, по которым вышел срок из оферты: ответить — 5 рабочих дней, вернуть деньги — 10."""

    title = "срок по оферте"
    parameter_name = "overdue"

    def lookups(self, request, model_admin):
        return (("yes", "Просрочены"),)

    def queryset(self, request, queryset):
        if self.value() != "yes":
            return queryset
        открытые = queryset.exclude(status__in=ReturnRequest.ОКОНЧАТЕЛЬНЫЕ)
        return queryset.filter(pk__in=[з.pk for з in открытые if з.overdue()])


@admin.register(ReturnRequest)
class ReturnRequestAdmin(admin.ModelAdmin):
    list_display = ("__str__", "покупатель", "сумма", "status", "created_at", "срок")
    list_filter = (ПросрочкаФильтр, "status", "created_at")
    search_fields = ("order__number", "order__first_name", "order__last_name", "order__phone")
    date_hierarchy = "created_at"
    inlines = (ReturnItemInline, ВозвратДенегПоЗаявкеInline)
    list_select_related = ("order", "user")

    class Media:
        # Красный цвет просроченного срока — классом: встроенные стили запрещает CSP
        css = {"all": ("admin/shop.css",)}

    form = ВозвратForm
    readonly_fields = ("order", "user", "reason", "refund_details", "к_возврату", "created_at",
                       "updated_at", "сроки", "через_банк")
    fieldsets = (
        (None, {"fields": ("order", "user", "status", "к_возврату", "через_банк", "created_at",
                           "сроки", "seen_version"),
                "description": "Вещи числятся на складе, пока заявка в статусе «Вещь получена» "
                               "или «Деньги возвращены»: поставите «Отказ» — они снова уйдут "
                               "с остатков. «Деньги возвращены» и «Отказ» — последние статусы, "
                               "после них заявку не меняют: при ошибочном отказе покупатель "
                               "подаёт заявку заново. «Деньги возвращены» — только после "
                               "записи в таблице «Возвраты денег» внизу."}),
        ("Заявка покупателя", {"fields": ("reason", "refund_details"),
                               "description": "Реквизиты — персональные данные: используйте "
                                              "только для возврата денег."}),
        ("Ответ магазина", {"fields": ("answer",),
                            "description": "Покупатель увидит его в кабинете, в разделе «Возвраты»."}),
    )

    def has_add_permission(self, request):
        # Заявку оформляет покупатель на сайте
        return False

    @admin.display(description="покупатель")
    def покупатель(self, obj):
        return ("%s %s" % (obj.order.first_name, obj.order.last_name)).strip()

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj is not None and obj.status in ReturnRequest.ОКОНЧАТЕЛЬНЫЕ:
            fields = (*fields, "status")
        return fields

    @admin.display(description="сумма")
    def сумма(self, obj):
        return рубли(obj.amount)

    @admin.display(description="к возврату деньгами")
    def к_возврату(self, obj):
        return рубли(obj.amount) if obj.pk else "—"

    @admin.display(description="срок")
    def срок(self, obj):
        просрочено = obj.overdue()
        if просрочено == "деньги":
            return format_html('<b class="is-overdue">вернуть деньги до {}</b>',
                               obj.refund_due.strftime("%d.%m"))
        if просрочено == "ответ":
            return format_html('<b class="is-overdue">ответить до {}</b>',
                               obj.answer_due.strftime("%d.%m"))
        if obj.status in ReturnRequest.ОКОНЧАТЕЛЬНЫЕ:
            return "—"
        if obj.status == ReturnRequest.Status.NEW:
            return "ответить до %s" % obj.answer_due.strftime("%d.%m")
        return "вернуть деньги до %s" % obj.refund_due.strftime("%d.%m")

    @admin.display(description="возврат через банк")
    def через_банк(self, obj):
        return ссылка_возврата(obj.order, obj) if obj.pk else "—"

    @admin.display(description="сроки по оферте")
    def сроки(self, obj):
        if not obj.pk:
            return "—"
        return ("Ответить покупателю — до %s (5 рабочих дней, п. 7.8). Вернуть деньги — "
                "до %s (10 рабочих дней, п. 7.11)." % (obj.answer_due.strftime("%d.%m.%Y"),
                                                       obj.refund_due.strftime("%d.%m.%Y")))

    def save_formset(self, request, form, formset, change):
        if formset.model is Refund:
            заказ = form.instance.order
            if сохранить_возвраты(request, formset, заказ):
                заказ.refresh_from_db()
                заказ.apply_refunds()
            return
        super().save_formset(request, form, formset, change)


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    """Весь журнал возвратов денег. Записывают возвраты в карточке заказа или заявки."""

    list_display = ("created_at", "order", "amount", "method", "state", "created_by_name", "note")
    list_filter = ("method", "state", "created_at")
    search_fields = ("order__number", "note", "created_by_name")
    date_hierarchy = "created_at"
    list_select_related = ("order",)
    fields = ("created_at", "order", "return_request", "amount", "method", "state", "note",
              "bank_reference", "created_by_name")
    readonly_fields = fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # Ошибочную запись удаляет только суперпользователь — это видно в истории
        return request.user.is_superuser

    def delete_model(self, request, obj):
        заказ = obj.order
        super().delete_model(request, obj)
        _пересчитать_оплату([заказ])

    def delete_queryset(self, request, queryset):
        заказы = list({запись.order for запись in queryset.select_related("order")})
        super().delete_queryset(request, queryset)
        _пересчитать_оплату(заказы)


def _пересчитать_оплату(заказы):
    """После удаления ошибочной записи статус оплаты снова по журналу."""
    for заказ in заказы:
        заказ.refresh_from_db()
        заказ.apply_refunds()


# --- Вход по коду ---------------------------------------------------------------------
@admin.register(TwoFactor)
class TwoFactorAdmin(admin.ModelAdmin):
    """Ключи входа по коду (main/two_factor.py). Видит и сбрасывает только суперпользователь.

    Сбросить — удалить запись: при следующем входе сотрудник отсканирует новый
    QR-код. Сам ключ здесь не показываем — он нужен только телефону сотрудника.
    """

    list_display = ("user", "подключён", "confirmed_at", "created_at")
    fields = ("user", "confirmed_at", "created_at")
    readonly_fields = fields

    @admin.display(description="подключён", boolean=True)
    def подключён(self, obj):
        return obj.confirmed_at is not None

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def delete_model(self, request, obj):
        user = obj.user
        super().delete_model(request, obj)
        notify_reset(user)

    def delete_queryset(self, request, queryset):
        users = [record.user for record in queryset.select_related("user")]
        super().delete_queryset(request, queryset)
        for user in users:
            notify_reset(user)


# --- Техническая поддержка -------------------------------------------------------------
class ПросрочкаОбращенияФильтр(admin.SimpleListFilter):
    """Обращения, у которых срок ответа вышел, а статус ещё не окончательный."""

    title = "срок ответа"
    parameter_name = "overdue"

    def lookups(self, request, model_admin):
        return (("yes", "Просрочены"), ("no", "В срок"))

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(
                due_at__lt=timezone.now(),
            ).exclude(status__in=(SupportTicket.Status.RESOLVED, SupportTicket.Status.CLOSED))
        if self.value() == "no":
            return queryset.filter(
                Q(due_at__gte=timezone.now()) |
                Q(status__in=(SupportTicket.Status.RESOLVED, SupportTicket.Status.CLOSED))
            )
        return queryset


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    """Обращения покупателей: очередь поддержки, сроки ответа и связь с базой знаний.

    Обращение из формы «Напишите нам» приходит со статусом «Новое» и обычным
    приоритетом. Сотрудник берёт его в работу (действием или в карточке),
    отвечает и записывает решение. Из решения одним действием создаётся статья
    базы знаний — она остаётся в панели и помогает по следующему похожему
    обращению.
    """

    list_display = ("number", "created_at", "subject", "заявитель", "category", "priority",
                    "status", "assignee", "срок")
    list_filter = ("status", "priority", "category", "channel", ПросрочкаОбращенияФильтр,
                   "created_at")
    search_fields = ("number", "subject", "message", "name", "email", "phone", "order__number")
    date_hierarchy = "created_at"
    list_select_related = ("assignee", "order", "user")
    readonly_fields = ("number", "created_at", "updated_at", "due_at", "first_response_at",
                       "closed_at", "просрочено")
    fieldsets = (
        (None, {"fields": ("number", "status", "priority", "assignee", "created_at",
                           "updated_at", "due_at", "просрочено"),
                "description": "Срок ответа зависит от приоритета: высокий — 4 часа, "
                               "обычный — сутки, низкий — трое суток. При смене приоритета "
                               "срок пересчитывается."}),
        ("Заявитель", {"fields": ("user", "name", "email", "phone", "channel", "order"),
                       "description": "Персональные данные покупателя: не выгружайте их за "
                                      "пределы рабочих задач."}),
        ("Суть обращения", {"fields": ("category", "subject", "message", "resolution",
                                       "article")}),
        ("Итоги", {"fields": ("first_response_at", "closed_at")}),
    )
    actions = ("взять_в_работу", "пометить_решёнными", "закрыть", "создать_статью_бз")

    @admin.display(description="заявитель")
    def заявитель(self, obj):
        return "%s <%s>" % (obj.name, obj.email) if obj.email else obj.name

    @admin.display(description="срок ответа")
    def срок(self, obj):
        if not obj.due_at:
            return "—"
        if obj.overdue:
            return format_html("{} — <strong>просрочено</strong>",
                               timezone.localtime(obj.due_at).strftime("%d.%m.%Y %H:%M"))
        if obj.status in (SupportTicket.Status.RESOLVED, SupportTicket.Status.CLOSED):
            return "закрыто"
        return timezone.localtime(obj.due_at).strftime("%d.%m.%Y %H:%M")

    @admin.display(description="просрочено", boolean=True)
    def просрочено(self, obj):
        return obj.overdue

    def save_model(self, request, obj, form, change):
        now = timezone.now()
        if obj.status in (SupportTicket.Status.IN_PROGRESS, SupportTicket.Status.WAITING,
                          SupportTicket.Status.RESOLVED, SupportTicket.Status.CLOSED):
            if obj.first_response_at is None:
                obj.first_response_at = now
        if obj.status == SupportTicket.Status.IN_PROGRESS and obj.assignee is None:
            obj.assignee = request.user
        if obj.status == SupportTicket.Status.CLOSED and obj.closed_at is None:
            obj.closed_at = now
        super().save_model(request, obj, form, change)

    def _взять(self, request, queryset, статус, текст):
        now = timezone.now()
        for обращение in queryset:
            обращение.status = статус
            if обращение.assignee is None:
                обращение.assignee = request.user
            if обращение.first_response_at is None:
                обращение.first_response_at = now
            if статус == SupportTicket.Status.CLOSED:
                обращение.closed_at = now
            обращение.save(update_fields=["status", "assignee", "first_response_at",
                                           "closed_at", "updated_at"])
        self.message_user(request, "%s: %d" % (текст, queryset.count()))

    @admin.action(description="Взять в работу")
    def взять_в_работу(self, request, queryset):
        self._взять(request, queryset, SupportTicket.Status.IN_PROGRESS, "Взято в работу")

    @admin.action(description="Пометить решёнными")
    def пометить_решёнными(self, request, queryset):
        self._взять(request, queryset, SupportTicket.Status.RESOLVED, "Помечено решёнными")

    @admin.action(description="Закрыть обращение")
    def закрыть(self, request, queryset):
        self._взять(request, queryset, SupportTicket.Status.CLOSED, "Закрыто обращений")

    @admin.action(description="Создать статьи базы знаний из выбранных обращений")
    def создать_статью_бз(self, request, queryset):
        создано = 0
        пропущено = 0
        for обращение in queryset:
            if not обращение.resolution.strip() or обращение.article_id:
                пропущено += 1
                continue
            статья = KnowledgeArticle.objects.create(
                title=обращение.subject[:200],
                category=обращение.category,
                problem=обращение.message,
                solution=обращение.resolution.strip(),
                keywords=обращение.subject,
                author=request.user,
            )
            обращение.article = статья
            обращение.save(update_fields=["article", "updated_at"])
            создано += 1
        if создано:
            self.message_user(request, "Создано статей базы знаний: %d" % создано)
        if пропущено:
            self.message_user(
                request,
                "Пропущено обращений: %d — нужна заполненная «Решение» и ещё нет статьи."
                % пропущено,
                messages.WARNING)


@admin.register(KnowledgeArticle)
class KnowledgeArticleAdmin(admin.ModelAdmin):
    """База знаний технической поддержки. Доступна только сотрудникам в панели.

    Покупателям статьи не показываются: публичной страницы базы знаний нет.
    Статья создаётся вручную или действием «Создать статьи базы знаний» из
    обращения — тогда в ней сохраняется текст решения.
    """

    list_display = ("title", "category", "is_checked", "author", "updated_at")
    list_filter = ("category", "is_checked")
    search_fields = ("title", "problem", "solution", "keywords")
    readonly_fields = ("author", "created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("title", "category", "keywords", "is_checked"),
                "description": "«Ключевые слова» — через запятую; по ним статью находит поиск в панели."}),
        ("Когда возникает", {"fields": ("problem",)}),
        ("Решение по шагам", {"fields": ("solution",)}),
        ("Служебное", {"fields": ("author", "created_at", "updated_at")}),
    )
    actions = ("отметить_проверенными", "снять_отметку")

    def save_model(self, request, obj, form, change):
        if not obj.author_id:
            obj.author = request.user
        super().save_model(request, obj, form, change)

    @admin.action(description="Отметить статьи проверенными")
    def отметить_проверенными(self, request, queryset):
        обновлено = queryset.update(is_checked=True)
        self.message_user(request, "Отмечено проверенными: %d" % обновлено)

    @admin.action(description="Снять отметку «проверена»")
    def снять_отметку(self, request, queryset):
        обновлено = queryset.update(is_checked=False)
        self.message_user(request, "Снята отметка: %d" % обновлено)
