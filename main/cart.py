# -*- coding: utf-8 -*-
"""
Корзина в сессии.

Хранится минимум: код товара, размер и количество. Название, цену и наличие
берём из базы при каждом показе — иначе в оформление всплыла бы устаревшая
цена из сессии.
"""

from decimal import Decimal

from .models import Product

SESSION_KEY = "cart"
# Больше десяти одинаковых вещей в одном заказе магазину не нужно, а без предела
# любой посетитель одним выдуманным заказом выкупал бы весь остаток размера
MAX_QTY = 10


def _key(slug, size):
    return "%s::%s" % (slug, size or "")


class Cart:
    def __init__(self, request):
        self.session = request.session
        # Только читаем: пустую корзину в сессию не пишем, иначе запись в базе
        # появлялась бы у каждого посетителя, даже у поискового робота
        self.items = dict(self.session.get(SESSION_KEY) or {})
        self.dropped = []  # что пришлось убрать или урезать — для сообщения покупателю

    def save(self):
        self.session[SESSION_KEY] = self.items
        self.session.modified = True

    @staticmethod
    def _on_sale(slugs):
        return {
            product.slug: product
            for product in Product.objects.filter(slug__in=slugs, is_published=True,
                                                  price__isnull=False)
            .select_related("category").prefetch_related("sizes", "photos")
        }

    @staticmethod
    def available(product, size):
        """Сколько штук можно заказать. У товара с размерами без размера — ноль."""
        sizes = list(product.sizes.all())
        if not size:
            return 0 if sizes else MAX_QTY
        row = next((s for s in sizes if s.label == size), None)
        return min(row.stock, MAX_QTY) if row else 0

    # --- изменение ------------------------------------------------------------------
    def add(self, product, size="", quantity=1):
        """Кладёт товар, не давая набрать больше остатка. False — положить нечего."""
        limit = self.available(product, size)
        if limit <= 0:
            return False
        key = _key(product.slug, size)
        wanted = self.items.get(key, {}).get("quantity", 0) + max(1, quantity)
        self.items[key] = {"slug": product.slug, "size": size or "",
                           "quantity": min(wanted, limit)}
        self.save()
        return True

    def set_quantity(self, key, quantity):
        row = self.items.get(key)
        if row is None:
            return
        product = self._on_sale([row["slug"]]).get(row["slug"])
        limit = self.available(product, row.get("size", "")) if product else 0
        if quantity <= 0 or limit <= 0:
            self.remove(key)
            return
        row["quantity"] = min(quantity, limit)
        self.save()

    def change(self, key, delta):
        row = self.items.get(key)
        if row:
            self.set_quantity(key, row["quantity"] + delta)

    def remove(self, key):
        if self.items.pop(key, None) is not None:
            self.save()

    def clear(self):
        if self.items:
            self.items = {}
            self.save()

    # --- чтение ---------------------------------------------------------------------
    def rows(self):
        """Позиции с товарами из базы.

        Снятое с продажи и закончившееся убираем, количество сверх остатка
        урезаем — сразу при показе, а не в момент оформления.
        """
        if not self.items:
            return []
        products = self._on_sale([row["slug"] for row in self.items.values()])
        out, changed = [], False
        for key, row in list(self.items.items()):
            product = products.get(row["slug"])
            available = self.available(product, row.get("size", "")) if product else 0
            if available <= 0:
                self.items.pop(key)
                self.dropped.append("«%s» больше нет в продаже — убрали из корзины"
                                    % product.name if product else
                                    "Одного товара больше нет в продаже — убрали из корзины")
                changed = True
                continue
            if row["quantity"] > available:
                row["quantity"] = available
                self.dropped.append("«%s»: в наличии %d шт., количество уменьшили"
                                    % (product.name, available))
                changed = True
            out.append({
                "key": key,
                "product": product,
                "size": row.get("size", ""),
                "quantity": row["quantity"],
                "available": available,
                "at_limit": row["quantity"] >= available,
                "subtotal": product.price * row["quantity"],
                "old_subtotal": (product.old_price or product.price) * row["quantity"],
            })
        if changed:
            self.save()
        return out

    @property
    def count(self):
        """Число вещей для значка в шапке — только тех, что ещё продаются."""
        if not self.items:
            return 0
        on_sale = set(Product.objects.filter(
            slug__in=[row["slug"] for row in self.items.values()], is_published=True
        ).values_list("slug", flat=True))
        return sum(row["quantity"] for row in self.items.values() if row["slug"] in on_sale)

    def totals(self):
        rows = self.rows()
        goods = sum((row["old_subtotal"] for row in rows), Decimal("0"))
        total = sum((row["subtotal"] for row in rows), Decimal("0"))
        return {
            "rows": rows,
            "goods": goods,
            "discount": goods - total,
            "total": total,
            "count": sum(row["quantity"] for row in rows),
        }
