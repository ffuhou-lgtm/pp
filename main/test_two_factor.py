# -*- coding: utf-8 -*-
"""
Вход в панель в два шага (main/two_factor.py): пароль, затем код из
приложения. Коды — по контрольным примерам RFC 6238, QR-код — по отпечаткам
результатов библиотеки segno (с ней сверялись все версии 1–10 и все маски).
"""

import hashlib
import io
import time

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from . import qr, totp
from .admin_site import ADMIN_CONFIRMED, ADMIN_SESSION_AGE, PASSWORD_OK
from .models import TwoFactor
from .tests import НАСТРОЙКИ, ПАРОЛЬ, в_админку
from .two_factor import CODE_LIMIT, PASSWORD_TTL

RFC_KEY = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"      # «12345678901234567890» в base32
QR = 'aria-label="QR-код ключа для приложения"'


def код(secret, сдвиг=0):
    return totp.code_at(secret, totp.current_step() + сдвиг)


class КодыTOTPТест(TestCase):

    def test_контрольные_примеры_rfc_6238(self):
        # RFC 6238, приложение B, SHA-1: восьмизначные коды, у нас последние шесть цифр
        for время, ожидание in ((59, "94287082"), (1111111109, "07081804"),
                                (1234567890, "89005924"), (2000000000, "69279037")):
            шаг = totp.current_step(время)
            self.assertEqual(totp.code_at(RFC_KEY, шаг, digits=8), ожидание)
            self.assertEqual(totp.code_at(RFC_KEY, шаг), ожидание[-6:])

    def test_соседний_шаг_принимается_дальний_нет(self):
        сейчас = 1_800_000_000
        шаг = totp.current_step(сейчас)
        for сдвиг in (-1, 0, 1):
            self.assertEqual(totp.verify(RFC_KEY, totp.code_at(RFC_KEY, шаг + сдвиг), now=сейчас),
                             шаг + сдвиг)
        for сдвиг in (-3, 2):
            self.assertIsNone(totp.verify(RFC_KEY, totp.code_at(RFC_KEY, шаг + сдвиг),
                                          now=сейчас))

    def test_использованный_код_не_проходит(self):
        сейчас = 1_800_000_000
        шаг = totp.current_step(сейчас)
        код_ = totp.code_at(RFC_KEY, шаг)
        self.assertEqual(totp.verify(RFC_KEY, код_, last_step=шаг - 1, now=сейчас), шаг)
        self.assertIsNone(totp.verify(RFC_KEY, код_, last_step=шаг, now=сейчас))

    def test_мусор_вместо_кода(self):
        for мусор in ("", None, "12345", "1234567", "12a456", "' OR 1=1"):
            self.assertIsNone(totp.verify(RFC_KEY, мусор))
        # Пробел посередине, как в приложении, — не помеха
        код_ = totp.code_at(RFC_KEY, totp.current_step())
        self.assertIsNotNone(totp.verify(RFC_KEY, код_[:3] + " " + код_[3:]))

    def test_ключ_и_ссылка_для_приложения(self):
        ключ = totp.new_secret()
        self.assertEqual(len(ключ), 32)
        self.assertNotEqual(ключ, totp.new_secret())
        ссылка = totp.provisioning_uri(ключ, "owner@example.ru")
        self.assertTrue(ссылка.startswith("otpauth://totp/GOLDENTOMORROW:owner@example.ru?"))
        self.assertIn("secret=%s" % ключ, ссылка)
        self.assertIn("issuer=GOLDENTOMORROW", ссылка)


class QRКодТест(TestCase):

    def отпечаток(self, текст, маска):
        биты = "".join("1" if c else "0" for row in qr.matrix(текст, mask=маска) for c in row)
        return hashlib.sha256(биты.encode()).hexdigest()[:16]

    def test_совпадает_с_эталонной_библиотекой(self):
        ссылка = ("otpauth://totp/GOLDENTOMORROW:owner%40example.ru?"
                  "secret=JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP&issuer=GOLDENTOMORROW")
        for текст, маска, версия, отпечаток in (
                ("A", 3, 1, "2092585037e9da56"),
                (ссылка, 5, 7, "3a9a0f1080d89b01"),
                ("u" * 200, 2, 10, "5609c6d6be611457")):
            with self.subTest(версия=версия):
                self.assertEqual(qr.choose_version(текст.encode()), версия)
                self.assertEqual(self.отпечаток(текст, маска), отпечаток)

    def test_svg_для_страницы(self):
        картинка = qr.svg(totp.provisioning_uri(totp.new_secret(), "owner@example.ru"))
        self.assertTrue(картинка.startswith("<svg "))
        self.assertIn('fill="#fff"', картинка)
        self.assertNotIn("<script", картинка)
        self.assertNotIn("style=", картинка)        # CSP сайта не пускает встроенные стили

    def test_слишком_длинный_текст(self):
        with self.assertRaises(ValueError):
            qr.matrix("x" * 214)


@override_settings(**НАСТРОЙКИ)
class ВходПоКодуТест(TestCase):

    def setUp(self):
        cache.clear()
        self.сотрудник = User.objects.create_user("owner@example.ru", email="owner@example.ru",
                                                  password=ПАРОЛЬ, is_staff=True,
                                                  is_superuser=True)
        self.client.force_login(self.сотрудник)
        self.пароль = reverse("shop:admin_enter")
        self.код = reverse("shop:admin_code")

    def панель_открыта(self):
        return self.client.get(reverse("admin:main_order_changelist")).status_code == 200

    def подключить(self):
        """Пароль, QR-код и первый код — как в первый раз."""
        self.client.post(self.пароль, {"password": ПАРОЛЬ})
        self.client.get(self.код)
        ключ = TwoFactor.objects.get(user=self.сотрудник).secret
        ответ = self.client.post(self.код, {"code": код(ключ)})
        self.assertRedirects(ответ, reverse("admin:index"), fetch_redirect_response=False)
        return ключ

    def test_первый_вход_пароль_qr_код(self):
        ответ = self.client.post(self.пароль, {"password": ПАРОЛЬ})
        self.assertTrue(ответ["Location"].startswith(self.код))
        self.assertFalse(self.панель_открыта())            # одного пароля мало

        страница = self.client.get(self.код)
        self.assertContains(страница, "Подключите вход по коду")
        self.assertContains(страница, QR)
        ключ = TwoFactor.objects.get(user=self.сотрудник).secret
        self.assertContains(страница, totp.grouped(ключ))
        self.assertIn("no-store", страница.headers.get("Cache-Control", ""))

        ответ = self.client.post(self.код, {"code": "000000" if код(ключ) != "000000" else "111111"})
        self.assertContains(ответ, "Код не подошёл")
        self.assertFalse(self.панель_открыта())

        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.client.post(self.код, {"code": код(ключ)})
        self.assertRedirects(ответ, reverse("admin:index"), fetch_redirect_response=False)
        self.assertTrue(self.панель_открыта())
        self.assertIsNotNone(TwoFactor.objects.get(user=self.сотрудник).confirmed_at)
        self.assertEqual(self.client.session.get_expiry_age(), ADMIN_SESSION_AGE)
        self.assertNotIn(PASSWORD_OK, self.client.session)
        # Письмо сотруднику: если подключал не он, узнает сразу
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("включён", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["owner@example.ru"])

    def test_следующий_вход_без_qr_и_код_второй_раз_не_проходит(self):
        ключ = self.подключить()
        использованный = код(ключ)
        self.client.post(reverse("admin:logout"))
        self.client.force_login(self.сотрудник)

        self.client.post(self.пароль, {"password": ПАРОЛЬ})
        страница = self.client.get(self.код)
        self.assertContains(страница, "Код из приложения")
        self.assertNotContains(страница, QR)
        self.assertNotContains(страница, totp.grouped(ключ))     # ключ больше не показываем

        # Подсмотренный код того же шага не откроет панель
        self.assertContains(self.client.post(self.код, {"code": использованный}), "Код не подошёл")
        self.assertFalse(self.панель_открыта())
        # Свежий код — следующего шага
        ответ = self.client.post(self.код, {"code": код(ключ, 1)})
        self.assertRedirects(ответ, reverse("admin:index"), fetch_redirect_response=False)

    def test_без_свежего_пароля_страница_кода_отправляет_к_паролю(self):
        ответ = self.client.get(self.код)
        self.assertTrue(ответ["Location"].startswith(self.пароль))
        self.client.post(self.пароль, {"password": ПАРОЛЬ})
        session = self.client.session
        session[PASSWORD_OK] = time.time() - PASSWORD_TTL - 1
        session.save()
        ответ = self.client.post(self.код, {"code": "123456"})
        self.assertTrue(ответ["Location"].startswith(self.пароль))
        self.assertFalse(self.панель_открыта())
        # До ключа дело не дошло: без свежего пароля его даже не заводят
        self.assertFalse(TwoFactor.objects.filter(user=self.сотрудник).exists())

    def test_перебор_кодов_закрывает_и_требует_пароль(self):
        ключ = self.подключить()
        self.client.post(reverse("admin:logout"))
        self.client.force_login(self.сотрудник)
        self.client.post(self.пароль, {"password": ПАРОЛЬ})
        for _ in range(CODE_LIMIT):
            self.client.post(self.код, {"code": "000000" if код(ключ, 1) != "000000" else "111111"})
        ответ = self.client.post(self.код, {"code": код(ключ, 1)})
        self.assertTrue(ответ["Location"].startswith(self.пароль))
        self.assertFalse(self.панель_открыта())
        # Даже с новым паролем — пока не выйдет окно блокировки
        self.client.post(self.пароль, {"password": ПАРОЛЬ})
        self.client.post(self.код, {"code": код(ключ, 1)})
        self.assertFalse(self.панель_открыта())

    def test_покупателю_страницы_нет(self):
        self.client.force_login(User.objects.create_user("buyer@example.ru", password=ПАРОЛЬ))
        self.assertEqual(self.client.get(self.код).status_code, 404)
        self.assertEqual(self.client.post(self.код, {"code": "123456"}).status_code, 404)

    def test_переход_после_кода_только_внутри_панели(self):
        заказы = reverse("admin:main_order_changelist")
        ответ = self.client.post(self.пароль + "?next=" + заказы, {"password": ПАРОЛЬ})
        self.assertIn("next=", ответ["Location"])
        self.client.get(ответ["Location"])
        ключ = TwoFactor.objects.get(user=self.сотрудник).secret
        ответ = self.client.post(self.код + "?next=" + заказы, {"code": код(ключ)})
        self.assertRedirects(ответ, заказы, fetch_redirect_response=False)

        self.client.post(reverse("admin:logout"))
        self.client.force_login(self.сотрудник)
        self.client.post(self.пароль, {"password": ПАРОЛЬ})
        ответ = self.client.post(self.код + "?next=https://evil.example/", {"code": код(ключ, 1)})
        self.assertRedirects(ответ, reverse("admin:index"), fetch_redirect_response=False)

    def test_форма_входа_админки_тоже_ведёт_к_коду(self):
        self.client.logout()
        ответ = self.client.post(reverse("admin:login"),
                                 {"username": "owner@example.ru", "password": ПАРОЛЬ,
                                  "next": reverse("admin:main_order_changelist")})
        self.assertTrue(ответ["Location"].startswith(self.код))
        self.assertIn("next=", ответ["Location"])
        self.assertFalse(self.панель_открыта())
        self.client.get(self.код)
        ключ = TwoFactor.objects.get(user=self.сотрудник).secret
        ответ = self.client.post(ответ["Location"], {"code": код(ключ)})
        self.assertRedirects(ответ, reverse("admin:main_order_changelist"),
                             fetch_redirect_response=False)

    @override_settings(ADMIN_2FA=False)
    def test_выключатель_возвращает_вход_по_паролю(self):
        ответ = self.client.post(self.пароль, {"password": ПАРОЛЬ})
        self.assertRedirects(ответ, reverse("admin:index"), fetch_redirect_response=False)
        self.assertTrue(self.панель_открыта())
        self.assertFalse(TwoFactor.objects.exists())

    def test_сброс_в_панели_только_суперпользователю(self):
        self.подключить()
        запись = TwoFactor.objects.get(user=self.сотрудник)
        менеджер = User.objects.create_user("manager", email="manager@example.ru",
                                            password=ПАРОЛЬ, is_staff=True)
        # Даже с выданными правами на записи — не суперпользователь сбросить не может
        менеджер.user_permissions.add(*Permission.objects.filter(codename__endswith="_twofactor"))
        чужой = Client()
        в_админку(чужой, менеджер)
        удалить = reverse("admin:main_twofactor_delete", args=[запись.pk])
        self.assertIn(чужой.get(удалить).status_code, (302, 403))
        self.assertIn(чужой.post(удалить, {"post": "yes"}).status_code, (302, 403))
        self.assertTrue(TwoFactor.objects.filter(pk=запись.pk).exists())

        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(удалить, {"post": "yes"})
        self.assertFalse(TwoFactor.objects.filter(pk=запись.pk).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("сброшен", mail.outbox[0].subject)
        # Ключа в панели не видно даже суперпользователю
        self.client.post(reverse("admin:logout"))
        self.client.force_login(self.сотрудник)
        self.подключить()
        запись = TwoFactor.objects.get(user=self.сотрудник)
        страница = self.client.get(reverse("admin:main_twofactor_change", args=[запись.pk]))
        self.assertNotContains(страница, запись.secret)

    def test_сброс_командой_на_сервере(self):
        self.подключить()
        mail.outbox.clear()
        вывод = io.StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command("reset_2fa", "owner@example.ru", stdout=вывод)
        self.assertIn("сброшен", вывод.getvalue())
        self.assertFalse(TwoFactor.objects.exists())
        self.assertEqual(len(mail.outbox), 1)
        вывод = io.StringIO()
        call_command("reset_2fa", "owner@example.ru", stdout=вывод)
        self.assertIn("не подключён", вывод.getvalue())

    def test_подтверждённая_панель_не_спрашивает_код(self):
        в_админку(self.client, self.сотрудник)
        self.assertIn(ADMIN_CONFIRMED, self.client.session)
        ответ = self.client.get(self.код)
        self.assertRedirects(ответ, reverse("admin:index"), fetch_redirect_response=False)
