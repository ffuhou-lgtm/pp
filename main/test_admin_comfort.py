# -*- coding: utf-8 -*-
"""
Удобство админки: предупреждения на главной, склад при возврате, отмена
оплаченного заказа, баннер из списка, удаление черновиков.

    python manage.py test main
"""

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Order, OrderItem, ProductSize, ReturnItem, ReturnRequest, ShopSettings
from .test_orders import товар
from .tests import НАСТРОЙКИ, в_админку

ПАРОЛЬ = "Ласточка-на-проводе-2026"


@override_settings(**НАСТРОЙКИ)
class УдобствоАдминкиТест(TestCase):

    def setUp(self):
        cache.clear()
        self.менеджер = User.objects.create_user("manager", password=ПАРОЛЬ, is_staff=True)
        self.менеджер.groups.add(Group.objects.get(name="Менеджер каталога"))
        в_админку(self.client, self.менеджер)
        self.платье = товар(price=1000, stock=3)

    def заказ(self, **kwargs):
        order = Order.objects.create(first_name="Анна", phone="+7 926 712 12 76",
                                     delivery_name="Курьер", total=2000, **kwargs)
        OrderItem.objects.create(order=order, product=self.платье, product_name="Платье",
                                 size="M", price=1000, quantity=2)
        return order

    def остаток(self):
        return ProductSize.objects.get(product=self.платье, label="M").stock

    def test_главная_предупреждает_о_почте_и_считает_новое(self):
        self.заказ()
        главная = self.client.get(reverse("admin:index"))
        self.assertContains(главная, "Письма о новых заказах никуда не уходят")
        self.assertContains(главная, "<b>1</b> новых заказов", html=False)
        настройки = ShopSettings.get()
        настройки.orders_email = "shop@example.ru"
        настройки.save()
        self.assertNotContains(self.client.get(reverse("admin:index")), "никуда не уходят")

    def test_полученный_возврат_возвращает_вещи_на_склад_один_раз(self):
        order = self.заказ(status=Order.Status.DONE)
        заявка = ReturnRequest.objects.create(order=order, reason="Размер")
        ReturnItem.objects.create(request=заявка, order_item=order.items.get(), quantity=1)
        for статус in (ReturnRequest.Status.RECEIVED, ReturnRequest.Status.REFUNDED):
            заявка.status = статус
            заявка.save()
        self.assertEqual(self.остаток(), 4)

    def test_отмена_оплаченного_напоминает_вернуть_деньги(self):
        order = self.заказ(payment_status=Order.PaymentStatus.PAID)
        адрес = reverse("admin:main_order_change", args=[order.pk])
        форма = self.client.get(адрес).context["adminform"].form
        data = {name: форма[name].value() or "" for name in форма.fields}
        data.update({"status": Order.Status.CANCELLED,
                     "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "1",
                     "items-MIN_NUM_FORMS": "0", "items-MAX_NUM_FORMS": "1000",
                     "items-0-id": order.items.get().pk, "items-0-order": order.pk,
                     "attempts-TOTAL_FORMS": "0", "attempts-INITIAL_FORMS": "0",
                     "attempts-MIN_NUM_FORMS": "0", "attempts-MAX_NUM_FORMS": "0"})
        ответ = self.client.post(адрес, data, follow=True)
        self.assertContains(ответ, "верните деньги покупателю")

    def test_баннер_выбирается_из_списка(self):
        страница = self.client.get(reverse("admin:main_collection_change",
                                            args=[1]))
        self.assertContains(страница, "Пшеница")

    def test_удалить_можно_только_непроданный(self):
        черновик = товар(name="Черновик", price=1)
        черновик.is_published = False
        черновик.save()
        удалить = lambda item: reverse("admin:main_product_delete", args=[item.pk])  # noqa: E731

        # Опубликованный, но не проданный — удалить можно сразу
        self.assertEqual(self.client.get(удалить(self.платье)).status_code, 200)
        self.client.post(удалить(черновик), {"post": "yes"})
        self.assertFalse(черновик.__class__.objects.filter(pk=черновик.pk).exists())

        self.заказ()                                                               # был продан
        self.assertEqual(self.client.get(удалить(self.платье)).status_code, 403)
        # В списке — своё «Удалить выбранные товары»: проданные оно отсеивает
        # (main/test_product_page.py, УдалениеТоваровТест)
        список = self.client.get(reverse("admin:main_product_changelist"))
        self.assertIn("delete_selected", список.context["action_form"].fields["action"].choices.__str__())
