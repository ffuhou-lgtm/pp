# -*- coding: utf-8 -*-
"""
Техническая поддержка: форма «Напишите нам», обращения, база знаний, seed_demo.

    python manage.py test main.test_support

Проверяется:
- сообщение из формы контактов сохраняется обращением в панели (и не теряется,
  даже если почта магазина не настроена); тема со своим заказом привязывает заказ;
- ловушка для роботов обращение не создаёт;
- сотрудник «Службы поддержки» видит обращения и базу знаний, но не каталог;
- действия «в работу», «решено», «закрыто», «создать статью БЗ»;
- срок ответа зависит от приоритета, просроченные видны в фильтре;
- базы знаний нет среди публичных страниц сайта;
- seed_demo создаёт демо-данные и не дублирует их при повторном запуске.
"""

from datetime import timedelta
from io import StringIO

from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (DeliveryMethod, KnowledgeArticle, Order, OrderItem, ReturnRequest,
                     ShopSettings, SupportTicket)
from .test_orders import товар
from .tests import НАСТРОЙКИ, в_админку

ПАРОЛЬ = "Пароль-для-тестов-2026"
ДАННЫЕ_ФОРМЫ = {
    "first_name": "Анна", "last_name": "Петрова", "email": "anna@example.test",
    "phone": "", "subject": "Не приходит письмо", "message": "Письмо не пришло за 10 минут.",
    "website": "",
}


@override_settings(**НАСТРОЙКИ)
class ОбращенияИзФормыТест(TestCase):

    def setUp(self):
        cache.clear()
        self.адрес = reverse("shop:contacts")

    def test_гость_создаёт_обращение(self):
        ответ = self.client.post(self.адрес, ДАННЫЕ_ФОРМЫ)
        self.assertEqual(ответ.status_code, 302)
        self.assertEqual(ответ["Location"], self.адрес + "#write")
        обращение = SupportTicket.objects.get()
        self.assertEqual(обращение.name, "Анна Петрова")
        self.assertEqual(обращение.email, "anna@example.test")
        self.assertEqual(обращение.subject, "Не приходит письмо")
        self.assertEqual(обращение.status, SupportTicket.Status.NEW)
        self.assertEqual(обращение.priority, SupportTicket.Priority.NORMAL)
        self.assertEqual(обращение.channel, SupportTicket.Channel.SITE)
        self.assertEqual(обращение.category, SupportTicket.Category.OTHER)
        self.assertIsNone(обращение.user)
        self.assertIsNone(обращение.order)
        self.assertTrue(обращение.number.startswith("ТП-"))
        self.assertIsNotNone(обращение.due_at)

    def test_робот_в_ловушке_обращение_не_создаёт(self):
        self.client.post(self.адрес, dict(ДАННЫЕ_ФОРМЫ, website="http://spam.example"))
        self.assertEqual(SupportTicket.objects.count(), 0)
        self.assertEqual(mail.outbox, [])

    def test_покупатель_с_заказом_привязывает_заказ_и_категорию(self):
        user = User.objects.create_user("anna@example.test", email="anna@example.test",
                                        password=ПАРОЛЬ, first_name="Анна", last_name="Петрова")
        заказ = Order.objects.create(user=user, first_name="Анна", last_name="Петрова",
                                     phone="+7 926 712 12 76", delivery_name="Курьер",
                                     total=6900)
        self.client.force_login(user)
        данные = dict(ДАННЫЕ_ФОРМЫ, subject="Вопрос по заказу № %s" % заказ.number)
        self.client.post(self.адрес, данные)
        обращение = SupportTicket.objects.get()
        self.assertEqual(обращение.user, user)
        self.assertEqual(обращение.order, заказ)
        self.assertEqual(обращение.category, SupportTicket.Category.ORDER)

    def test_без_почты_магазина_обращение_сохраняется(self):
        ShopSettings.objects.filter(pk=1).update(orders_email="")
        self.client.post(self.адрес, ДАННЫЕ_ФОРМЫ)
        self.assertEqual(SupportTicket.objects.count(), 1)
        # Покупатель всё равно видит подтверждение, а обращение осталось в панели
        обращение = SupportTicket.objects.get()
        self.assertEqual(обращение.status, SupportTicket.Status.NEW)


@override_settings(**НАСТРОЙКИ)
class ПоддержкаАдминТест(TestCase):

    def setUp(self):
        cache.clear()
        self.марина = User.objects.create_user("marina", password=ПАРОЛЬ, is_staff=True)
        self.марина.groups.add(Group.objects.get(name="Служба поддержки"))
        в_админку(self.client, self.марина)

    def обращение(self, **kwargs):
        данные = dict(name="Анна Петрова", email="anna@example.test",
                      subject="Не приходит письмо", message="Письмо не пришло за 10 минут.",
                      category="account", priority="normal")
        данные.update(kwargs)
        return SupportTicket.objects.create(**данные)

    def действие(self, action, *объекты):
        return self.client.post(reverse("admin:main_supportticket_changelist"), {
            "action": action, "_selected_action": [str(о.pk) for о in объекты]})

    def test_список_и_карточка_открываются(self):
        обращение = self.обращение()
        self.assertEqual(self.client.get(
            reverse("admin:main_supportticket_changelist")).status_code, 200)
        self.assertEqual(self.client.get(
            reverse("admin:main_supportticket_change", args=[обращение.pk])).status_code, 200)
        self.assertEqual(self.client.get(
            reverse("admin:main_knowledgearticle_changelist")).status_code, 200)

    def test_взять_в_работу_назначает_исполнителя_и_первый_ответ(self):
        обращение = self.обращение()
        ответ = self.действие("взять_в_работу", обращение)
        self.assertEqual(ответ.status_code, 302)
        обращение.refresh_from_db()
        self.assertEqual(обращение.status, SupportTicket.Status.IN_PROGRESS)
        self.assertEqual(обращение.assignee, self.марина)
        self.assertIsNotNone(обращение.first_response_at)

    def test_решено_и_закрыто_ставят_даты(self):
        первое = self.обращение(subject="Первое")
        второе = self.обращение(subject="Второе")
        self.действие("пометить_решёнными", первое)
        первое.refresh_from_db()
        self.assertEqual(первое.status, SupportTicket.Status.RESOLVED)
        self.assertIsNone(первое.closed_at)
        self.действие("закрыть", второе)
        второе.refresh_from_db()
        self.assertEqual(второе.status, SupportTicket.Status.CLOSED)
        self.assertIsNotNone(второе.closed_at)

    def test_статья_из_решения_создаётся_один_раз(self):
        обращение = self.обращение(
            subject="Не приходит письмо с кодом", category="account",
            message="Письмо не пришло.", resolution="Проверьте папку «Спам» и запросите код снова.")
        без_решения = self.обращение(subject="Без решения")
        self.действие("создать_статью_бз", обращение, без_решения)
        self.assertEqual(KnowledgeArticle.objects.count(), 1)
        статья = KnowledgeArticle.objects.get()
        self.assertEqual(статья.title, "Не приходит письмо с кодом")
        self.assertEqual(статья.category, "account")
        self.assertEqual(статья.solution, "Проверьте папку «Спам» и запросите код снова.")
        self.assertEqual(статья.author, self.марина)
        обращение.refresh_from_db()
        self.assertEqual(обращение.article, статья)
        # Повторное действие статью не дублирует
        self.действие("создать_статью_бз", обращение)
        self.assertEqual(KnowledgeArticle.objects.count(), 1)

    def test_статья_создаётся_и_руками_с_автором(self):
        ответ = self.client.post(reverse("admin:main_knowledgearticle_add"), {
            "title": "Как выбрать размер", "category": "product", "keywords": "размер, таблица",
            "problem": "Сомнения между размерами.", "solution": "1. Откройте таблицу размеров.",
            "is_checked": "on"})
        self.assertEqual(ответ.status_code, 302)
        статья = KnowledgeArticle.objects.get()
        self.assertEqual(статья.author, self.марина)
        self.assertTrue(статья.is_checked)

    def test_срок_ответа_зависит_от_приоритета(self):
        now = timezone.now()
        обычное = self.обращение(priority="normal")
        self.assertAlmostEqual((обычное.due_at - now).total_seconds(), 24 * 3600, delta=60)
        обычное.priority = "high"
        обычное.save()
        обычное.refresh_from_db()
        self.assertAlmostEqual((обычное.due_at - обычное.created_at).total_seconds(),
                               4 * 3600, delta=5)
        обычное.priority = "low"
        обычное.save()
        обычное.refresh_from_db()
        self.assertAlmostEqual((обычное.due_at - обычное.created_at).total_seconds(),
                               72 * 3600, delta=5)

    def test_просроченное_видно_в_фильтре(self):
        старое = self.обращение(subject="Просроченное", priority="high")
        SupportTicket.objects.filter(pk=старое.pk).update(
            created_at=timezone.now() - timedelta(days=2),
            due_at=timezone.now() - timedelta(days=1))
        решённое = self.обращение(subject="Решённое", status="resolved")
        SupportTicket.objects.filter(pk=решённое.pk).update(
            due_at=timezone.now() - timedelta(days=1))
        ответ = self.client.get(reverse("admin:main_supportticket_changelist") + "?overdue=yes")
        self.assertContains(ответ, "Просроченное")
        self.assertNotContains(ответ, "Решённое")
        self.assertTrue(SupportTicket.objects.get(pk=старое.pk).overdue)
        self.assertFalse(SupportTicket.objects.get(pk=решённое.pk).overdue)

    def test_база_знаний_не_имеет_публичной_страницы(self):
        self.assertEqual(self.client.get("/help/").status_code, 404)
        статья = KnowledgeArticle.objects.create(title="Проверка", solution="Шаги")
        self.assertEqual(self.client.get("/%s/" % статья.pk).status_code, 404)

    def test_служба_поддержки_не_попадает_в_каталог_и_пользователей(self):
        self.assertEqual(self.client.get(reverse("admin:main_product_changelist")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:auth_user_changelist")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:main_shopsettings_changelist")).status_code, 403)
        # Заказы видит только для просмотра: открыть карточку можно, изменить — нет
        платье = товар()
        заказ = Order.objects.create(first_name="Анна", phone="+7 926 712 12 76",
                                     delivery_name="Курьер", total=6900)
        OrderItem.objects.create(order=заказ, product=платье, product_name=платье.name,
                                 size="M", price=платье.price, quantity=1)
        self.assertEqual(self.client.get(
            reverse("admin:main_order_change", args=[заказ.pk])).status_code, 200)
        ответ = self.client.post(reverse("admin:main_order_change", args=[заказ.pk]), {
            "status": "confirmed", "payment_status": "paid"})
        self.assertEqual(ответ.status_code, 403)
        self.assertEqual(self.client.get(
            reverse("admin:main_returnrequest_changelist")).status_code, 200)


@override_settings(**НАСТРОЙКИ)
class ДемоДанныеТест(TestCase):

    def setUp(self):
        cache.clear()
        for индекс in range(3):
            товар(name="Демо-товар %d" % индекс, stock=2)

    def test_seed_demo_создаёт_данные_и_не_дублирует(self):
        вывод = StringIO()
        call_command("seed_demo", stdout=вывод)
        self.assertEqual(User.objects.filter(username="demo_catalog").count(), 1)
        сотрудник = User.objects.get(username="demo_support")
        self.assertTrue(сотрудник.is_staff)
        self.assertEqual(list(сотрудник.groups.values_list("name", flat=True)),
                         ["Служба поддержки"])
        покупатель = User.objects.get(username="demo_buyer")
        self.assertEqual(list(покупатель.groups.all()), [])
        self.assertEqual(Order.objects.filter(user=покупатель).count(), 3)
        self.assertEqual(ReturnRequest.objects.count(), 1)
        self.assertEqual(SupportTicket.objects.count(), 14)
        self.assertEqual(KnowledgeArticle.objects.count(), 10)
        # Есть обращения с просроченным сроком и разные статусы
        self.assertTrue(any(т.overdue for т in SupportTicket.objects.all()))
        self.assertTrue(SupportTicket.objects.filter(
            status=SupportTicket.Status.CLOSED, closed_at__isnull=False).exists())
        self.assertEqual(SupportTicket.objects.filter(article__isnull=False).count(), 8)
        # Связи с заказами и покупателем проставлены
        self.assertTrue(SupportTicket.objects.filter(user=покупатель, order__isnull=False).exists())

        вывод2 = StringIO()
        call_command("seed_demo", stdout=вывод2)
        self.assertIn("создано 0", вывод2.getvalue())
        self.assertEqual(Order.objects.filter(user=покупатель).count(), 3)
        self.assertEqual(ReturnRequest.objects.count(), 1)
        self.assertEqual(SupportTicket.objects.count(), 14)
        self.assertEqual(KnowledgeArticle.objects.count(), 10)
