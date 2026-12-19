# -*- coding: utf-8 -*-
"""
Разметка товара для поисковиков (schema.org в формате JSON-LD).

По ней Google показывает товар в поиске карточкой: фото, цена, наличие,
доставка, возврат. Все данные — из базы, ничего не вписано руками:
поменяли цену доставки или срок возврата в панели — разметка следом.

Чего здесь нет намеренно:
- рейтинга и отзывов: на сайте их нет, а выдуманные Google запрещает;
- курьера по Москве и самовывоза: регион внутри страны Google для России
  не понимает, и курьер за 350 ₽ выглядел бы доставкой по всей стране,
  а самовывоз доставкой не считается. В разметку идёт доставка по России —
  способ с «Росси» в названии.
"""

import json
import re

from django.utils.safestring import mark_safe

from .models import DeliveryMethod, ShopSettings

BRAND = "GOLDENTOMORROW"
SCHEMA = "https://schema.org/"

# «2–7 дней, отправим трек-номер» → 2 и 7; «Завтра, …» → 1 и 1
_DAYS_RANGE = re.compile(r"(\d+)\s*[–—-]\s*(\d+)\s*дн", re.IGNORECASE)
_DAYS_ONE = re.compile(r"(\d+)\s*дн", re.IGNORECASE)


def json_ld(data):
    """JSON для <script type="application/ld+json">.

    <, > и & заменяются кодами: название товара «</script>…» иначе
    закрыло бы тег и стало частью страницы. Так же делает json_script
    в Django.
    """
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for char, code in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026")):
        text = text.replace(char, code)
    return mark_safe(text)


def _days(note):
    """Срок доставки из пояснения к способу: (от, до) в днях или None."""
    note = note or ""
    found = _DAYS_RANGE.search(note)
    if found:
        return int(found.group(1)), int(found.group(2))
    if "завтра" in note.lower():
        return 1, 1
    found = _DAYS_ONE.search(note)
    if found:
        return int(found.group(1)), int(found.group(1))
    return None


def _days_value(low, high):
    return {"@type": "QuantitativeValue", "minValue": low, "maxValue": high, "unitCode": "DAY"}


def shipping(price):
    """Доставка по России для товара этой цены или None, если такой нет."""
    method = (DeliveryMethod.objects.filter(is_active=True, name__icontains="росси")
              .order_by("position", "pk").first())
    if method is None:
        return None
    rate = method.price
    if method.free_from is not None and price is not None and price >= method.free_from:
        rate = 0
    details = {
        "@type": "OfferShippingDetails",
        "shippingRate": {"@type": "MonetaryAmount", "value": float(rate), "currency": "RUB"},
        "shippingDestination": {"@type": "DefinedRegion", "addressCountry": "RU"},
    }
    days = _days(method.note)
    if days:
        details["deliveryTime"] = {
            "@type": "ShippingDeliveryTime",
            # Собираем заказ за день: «забрать завтра», «курьер завтра»
            "handlingTime": _days_value(0, 1),
            "transitTime": _days_value(*days),
        }
    return details


def return_policy():
    """Возврат: срок — из «Настроек магазина», как на главной и в «Доставке».

    Вещь возвращают почтой или в офис; обратную пересылку оплачивает
    покупатель — так по закону о защите прав потребителей (ст. 26.1) и
    так решила заказчица.
    """
    return {
        "@type": "MerchantReturnPolicy",
        "applicableCountry": "RU",
        "returnPolicyCategory": SCHEMA + "MerchantReturnFiniteReturnWindow",
        "merchantReturnDays": ShopSettings.get().return_days,
        "returnMethod": [SCHEMA + "ReturnByMail", SCHEMA + "ReturnInStore"],
        "returnFees": SCHEMA + "ReturnFeesCustomerResponsibility",
    }


def product_schema(request, product):
    """Разметка Product для страницы товара — строка, готовая для шаблона."""
    url = request.build_absolute_uri(product.get_absolute_url())
    images = [request.build_absolute_uri(photo.image_url)
              for photo in product.photos.all() if photo.image_url]

    offer = {
        "@type": "Offer",
        "url": url,
        "priceCurrency": "RUB",
        "price": "%.2f" % product.price,
        "availability": SCHEMA + ("InStock" if product.in_stock else "OutOfStock"),
        "itemCondition": SCHEMA + "NewCondition",
        "hasMerchantReturnPolicy": return_policy(),
    }
    delivery = shipping(product.price)
    if delivery:
        offer["shippingDetails"] = delivery

    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": product.name,
        "url": url,
        "sku": product.article,
        "brand": {"@type": "Brand", "name": BRAND},
        "image": images,
        "offers": offer,
    }
    description = (product.description or "").strip()
    if description:
        data["description"] = description
    return json_ld(data)
