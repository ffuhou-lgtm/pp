# -*- coding: utf-8 -*-
"""
Роли сотрудников, журнал событий безопасности и команды мониторинга.

    python manage.py test main.test_roles_security

Проверяется:
- миграция 0030 завела роли «Менеджер заказов» и «Служба поддержки» с нужным
  набором прав, а «Менеджер каталога» не получил лишнего;
- матрица доступа к разделам панели для каждой роли (принцип минимальных прав);
- события безопасности (неудачный вход, блокировка, CSRF, лимит частых форм)
  пишутся в logger main.security;
- security_report читает журнал и считает события за период;
- healthcheck проверяет базу, свежесть бэкапа и проверки восстановления;
- у рядового сотрудника нет прав на удаление обращений, статей и заказов.
"""

import shutil
import tempfile
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import Order, ProductSize
from .test_orders import товар
from .tests import НАСТРОЙКИ, в_админку

ПАРОЛЬ = "Пароль-для-тестов-2026"

ПРАВА_ЗАКАЗОВ = {
    "view_order", "change_order", "view_orderitem",
    "view_returnrequest", "change_returnrequest", "view_returnitem", "change_returnitem",
    "view_refund", "view_paymentattempt", "view_product", "view_productphoto",
}
ПРАВА_ПОДДЕРЖКИ = {
    "view_supportticket", "add_supportticket", "change_supportticket",
    "view_knowledgearticle", "add_knowledgearticle", "change_knowledgearticle",
    "view_order", "view_orderitem", "view_returnrequest", "view_returnitem",
}


def сотрудник(логин, роль):
    user = User.objects.create_user(логин, password=ПАРОЛЬ, is_staff=True)
    if роль:
        user.groups.add(Group.objects.get(name=роль))
    return user


def права_группы(имя):
    return set(Group.objects.get(name=имя).permissions.filter(
        content_type__app_label="main").values_list("codename", flat=True))


@override_settings(**НАСТРОЙКИ)
class РолиИПраваТест(TestCase):

    def setUp(self):
        cache.clear()
        self.каталог = сотрудник("catalog", "Менеджер каталога")
        self.заказы = сотрудник("orders", "Менеджер заказов")
        self.поддержка = сотрудник("support", "Служба поддержки")
        self.клиенты = {}
        for имя, user in (("каталог", self.каталог), ("заказы", self.заказы),
                          ("поддержка", self.поддержка)):
            клиент = Client()
            в_админку(клиент, user)
            self.клиенты[имя] = клиент

    def test_состав_прав_ролей(self):
        self.assertEqual(права_группы("Менеджер заказов"), ПРАВА_ЗАКАЗОВ)
        self.assertEqual(права_группы("Служба поддержки"), ПРАВА_ПОДДЕРЖКИ)
        каталог = права_группы("Менеджер каталога")
        self.assertEqual(len(каталог), 41)
        self.assertFalse(каталог & {"view_supportticket", "view_knowledgearticle"})
        # Ни у одной роли нет прав на удаление и на управление сотрудниками
        for роль in ("Менеджер заказов", "Служба поддержки"):
            права = права_группы(роль)
            self.assertFalse([п for п in права if п.startswith("delete_")], роль)
            self.assertFalse([п for п in права if п.endswith("_user") or п.endswith("_group")], роль)

    def test_менеджер_заказов_видит_заказы_и_возвраты_но_не_каталог_на_правку(self):
        клиент = self.клиенты["заказы"]
        for имя in ("main_order_changelist", "main_returnrequest_changelist",
                    "main_product_changelist", "main_refund_changelist"):
            self.assertEqual(клиент.get(reverse("admin:%s" % имя)).status_code, 200, имя)
        for имя in ("main_product_add", "auth_user_changelist", "main_shopsettings_changelist",
                    "main_supportticket_changelist", "main_knowledgearticle_changelist",
                    "main_collection_changelist"):
            self.assertEqual(клиент.get(reverse("admin:%s" % имя)).status_code, 403, имя)
        self.assertTrue(self.заказы.has_perm("main.view_product"))
        self.assertFalse(self.заказы.has_perm("main.change_product"))
        self.assertFalse(self.заказы.has_perm("main.delete_order"))

    def test_служба_поддержки_работает_с_обращениями_и_базой_знаний(self):
        клиент = self.клиенты["поддержка"]
        for имя in ("main_supportticket_changelist", "main_supportticket_add",
                    "main_knowledgearticle_changelist", "main_knowledgearticle_add",
                    "main_order_changelist", "main_returnrequest_changelist"):
            self.assertEqual(клиент.get(reverse("admin:%s" % имя)).status_code, 200, имя)
        for имя in ("main_product_changelist", "main_product_add", "auth_user_changelist",
                    "main_shopsettings_changelist", "main_refund_changelist",
                    "main_order_add", "main_collection_changelist"):
            self.assertEqual(клиент.get(reverse("admin:%s" % имя)).status_code, 403, имя)
        self.assertFalse(self.поддержка.has_perm("main.change_order"))
        self.assertFalse(self.поддержка.has_perm("main.delete_supportticket"))
        self.assertFalse(self.поддержка.has_perm("main.delete_knowledgearticle"))

    def test_менеджер_каталога_не_видит_поддержку_и_сотрудников(self):
        клиент = self.клиенты["каталог"]
        self.assertEqual(клиент.get(reverse("admin:main_product_changelist")).status_code, 200)
        self.assertEqual(клиент.get(reverse("admin:main_order_changelist")).status_code, 200)
        for имя in ("main_supportticket_changelist", "main_knowledgearticle_changelist",
                    "auth_user_changelist"):
            self.assertEqual(клиент.get(reverse("admin:%s" % имя)).status_code, 403, имя)
        # Настройки магазина менеджеру каталога доступны, как и раньше (миграция 0009)
        self.assertTrue(self.каталог.has_perm("main.change_shopsettings"))

    def test_главная_панели_открывается_у_каждой_роли(self):
        for имя, клиент in self.клиенты.items():
            ответ = клиент.get(reverse("admin:index"))
            self.assertEqual(ответ.status_code, 200, имя)
        # У поддержки на главной есть кнопки «Обращения» и «База знаний», у каталога — нет
        self.assertContains(self.клиенты["поддержка"].get(reverse("admin:index")), "Обращения")
        self.assertNotContains(self.клиенты["каталог"].get(reverse("admin:index")),
                               reverse("admin:main_supportticket_changelist"))

    def test_удалять_обращения_может_только_суперпользователь(self):
        from .models import SupportTicket

        обращение = SupportTicket.objects.create(name="Анна", email="anna@example.test",
                                                 subject="Вопрос", message="Текст")
        клиент = self.клиенты["поддержка"]
        self.assertEqual(клиент.get(
            reverse("admin:main_supportticket_delete", args=[обращение.pk])).status_code, 403)
        # Действия «удалить выбранные» в списке у роли нет
        ответ = клиент.post(reverse("admin:main_supportticket_changelist"),
                             {"action": "delete_selected",
                              "_selected_action": [str(обращение.pk)]})
        self.assertNotEqual(ответ.status_code, 500)
        self.assertTrue(SupportTicket.objects.filter(pk=обращение.pk).exists())
        админ_клиент = Client()
        в_админку(админ_клиент, User.objects.create_superuser("root", password=ПАРОЛЬ))
        self.assertEqual(админ_клиент.get(
            reverse("admin:main_supportticket_delete", args=[обращение.pk])).status_code, 200)

    def test_заказ_меняют_менеджер_заказов_и_менеджер_каталога(self):
        платье = товар()
        заказ = Order.objects.create(first_name="Анна", phone="+7 926 712 12 76",
                                     delivery_name="Курьер", total=5400)
        # Поддержка заказы только смотрит, менять статус не может
        self.assertFalse(self.поддержка.has_perm("main.change_order"))
        self.assertTrue(self.заказы.has_perm("main.change_order"))
        # Так задумано с миграции 0012: менеджер каталога тоже отмечает статус и оплату
        self.assertTrue(self.каталог.has_perm("main.change_order"))
        self.assertFalse(self.заказы.has_perm("main.delete_order"))


@override_settings(**НАСТРОЙКИ)
class ЖурналБезопасностиТест(TestCase):

    def setUp(self):
        cache.clear()

    def test_неудачный_вход_в_панель_пишется_в_журнал(self):
        with self.assertLogs("main.security", level="WARNING") as журнал:
            self.client.post(reverse("admin:login"),
                             {"username": "razrab", "password": "неверный-пароль"})
        записи = "\n".join(журнал.output)
        self.assertIn("LOGIN_FAILED", записи)
        self.assertIn("логин=razrab", записи)
        self.assertIn("адрес=127.0.0.1", записи)
        self.assertNotIn("неверный-пароль", записи)

    def test_блокировка_входа_пишется_в_журнал(self):
        from .admin_site import LOGIN_LIMIT_IP

        with self.assertLogs("main.security", level="WARNING") as журнал:
            for _ in range(LOGIN_LIMIT_IP):
                self.client.post(reverse("admin:login"),
                                 {"username": "razrab", "password": "неверный-пароль"})
            ответ = self.client.post(reverse("admin:login"),
                                     {"username": "razrab", "password": "неверный-пароль"})
        self.assertEqual(ответ.status_code, 429)
        self.assertIn("LOGIN_BLOCKED", "\n".join(журнал.output))

    def test_отказ_и_повтор_csrf_пишутся_в_журнал(self):
        клиент = Client(enforce_csrf_checks=True)
        with self.assertLogs("main.security", level="WARNING") as журнал:
            ответ = клиент.post(reverse("shop:cart_add"), {"slug": "x", "size": "M"})
        self.assertEqual(ответ.status_code, 403)
        self.assertIn("CSRF_FAILED", "\n".join(журнал.output))
        with self.assertLogs("main.security", level="WARNING") as журнал:
            ответ = клиент.post(reverse("shop:contacts"), {"message": "Привет"})
        self.assertEqual(ответ.status_code, 302)
        self.assertIn("CSRF_RETRY", "\n".join(журнал.output))

    def test_частые_отправки_формы_пишутся_в_журнал(self):
        данные = {"first_name": "Анна", "last_name": "Петрова", "email": "anna@example.test",
                  "phone": "", "subject": "Вопрос", "message": "Текст вопроса", "website": ""}
        with self.assertLogs("main.security", level="WARNING") as журнал:
            for _ in range(5):
                self.assertEqual(self.client.post(reverse("shop:contacts"), данные).status_code, 302)
            ответ = self.client.post(reverse("shop:contacts"), данные)
        self.assertEqual(ответ.status_code, 429)
        self.assertIn("RATE_LIMIT", "\n".join(журнал.output))
        self.assertIn("форма=contacts", "\n".join(журнал.output))


class КомандыМониторингаТест(TestCase):

    def setUp(self):
        self.папка = tempfile.mkdtemp(prefix="gd-health-")
        self.настройки = override_settings(LOG_DIR=Path(self.папка))
        self.настройки.enable()
        (Path(self.папка) / "backup").mkdir()

    def tearDown(self):
        self.настройки.disable()
        shutil.rmtree(self.папка, ignore_errors=True)

    def записать_журнал(self, строки):
        путь = Path(self.папка) / "security.log"
        путь.write_text("\n".join(строки) + "\n", encoding="utf-8")

    def test_security_report_считает_события_за_период(self):
        now = datetime.now()
        свежая = now.strftime("%Y-%m-%d %H:%M:%S")
        старая = (now - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
        self.записать_журнал([
            "%s,123 WARNING main.security LOGIN_FAILED адрес=203.0.113.5 логин=admin" % свежая,
            "%s,124 WARNING main.security LOGIN_FAILED адрес=203.0.113.5 логин=admin" % свежая,
            "%s,125 WARNING main.security LOGIN_BLOCKED адрес=203.0.113.5 логин=admin" % свежая,
            "%s,126 WARNING main.security CSRF_FAILED путь=/cart/ адрес=127.0.0.1 причина=нет" % свежая,
            "%s,127 WARNING main.security LOGIN_FAILED адрес=198.51.100.1 логин=old" % старая,
            "просто строка без формата",
        ])
        вывод = StringIO()
        call_command("security_report", "--days", "7", stdout=вывод)
        текст = вывод.getvalue()
        self.assertIn("LOGIN_FAILED", текст)
        self.assertIn("203.0.113.5", текст)
        self.assertNotIn("198.51.100.1", текст)
        self.assertIn("Всего событий за период: 4", текст)
        self.assertIn("Последние блокировки и отказы", текст)
        self.assertNotIn("old", текст)

    def test_security_report_пишет_файл_и_переживает_пустой_журнал(self):
        выходной = Path(self.папка) / "отчёты" / "сводка.txt"
        вывод = StringIO()
        call_command("security_report", "--output", str(выходной), stdout=вывод)
        self.assertIn("Событий за период нет", вывод.getvalue())
        self.assertTrue(выходной.exists())
        self.assertIn("Событий за период нет", выходной.read_text(encoding="utf-8"))

    def test_healthcheck_в_норме_при_свежих_бэкапе_и_проверке(self):
        now = datetime.now()
        штамп = now.strftime("%Y-%m-%d %H:%M:%S")
        (Path(self.папка) / "backup" / "backup.log").write_text(
            "%s  === Бэкап начат\n%s  === Бэкап завершён успешно: db-2026.sqlite3\n"
            % (штамп, штамп), encoding="utf-8")
        (Path(self.папка) / "backup" / "last-restore-check.txt").write_text(
            "%s  OK  база: db-2026.sqlite3\n" % штамп, encoding="utf-8")
        with override_settings(DEBUG=False):
            вывод = StringIO()
            call_command("healthcheck", stdout=вывод)
        текст = вывод.getvalue()
        self.assertIn("состояние в норме", текст)
        self.assertIn("[OK  ] База данных", текст)
        self.assertIn("[OK  ] Резервная копия", текст)
        self.assertIn("[OK  ] Проверка восстановления", текст)
        self.assertIn("DEBUG=0", текст)

    def test_healthcheck_возвращает_ошибку_при_старом_бэкапе(self):
        старое = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
        (Path(self.папка) / "backup" / "backup.log").write_text(
            "%s  === Бэкап завершён успешно: db-2026.sqlite3\n" % старое, encoding="utf-8")
        (Path(self.папка) / "backup" / "last-restore-check.txt").write_text(
            "%s  OK  база: db-2026.sqlite3\n"
            % (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S"),
            encoding="utf-8")
        вывод = StringIO()
        with self.assertRaises(SystemExit) as конец:
            call_command("healthcheck", stdout=вывод)
        self.assertEqual(конец.exception.code, 1)
        текст = вывод.getvalue()
        self.assertIn("[FAIL] Резервная копия", текст)
        self.assertIn("[FAIL] Проверка восстановления", текст)
        self.assertIn("НУЖНО ВНИМАНИЕ", текст)

    def test_healthcheck_без_журналов_не_падает(self):
        вывод = StringIO()
        with override_settings(DEBUG=False):
            call_command("healthcheck", stdout=вывод)
        текст = вывод.getvalue()
        self.assertIn("[WARN] Резервная копия", текст)
        self.assertIn("[WARN] Проверка восстановления", текст)
        self.assertIn("состояние в норме", текст)
