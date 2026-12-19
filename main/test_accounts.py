# -*- coding: utf-8 -*-
"""
Покупатели на сайте: регистрация, вход, выход, личные данные, удаление.

    python manage.py test main

Каждая проверка повторяет то, что делает человек или злоумышленник:
заводит аккаунт, ошибается паролем, подсовывает чужой адрес перехода.
"""

import re
from urllib.parse import quote

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from .admin_site import ADMIN_SESSION_AGE, LOGIN_LIMIT_IP
from .models import DeliveryMethod, Profile
from .tests import НАСТРОЙКИ

ПАРОЛЬ = "Ласточка-на-проводе-2026"


def покупатель(email="anna@example.ru", **kwargs):
    user = User.objects.create_user(email, email=email, password=ПАРОЛЬ, **kwargs)
    Profile.objects.create(user=user, phone="+7 926 000 00 00")
    return user


def анкета(**kwargs):
    data = {"name": "Анна Петрова", "phone": "+7 926 712 12 76",
            "email": "anna@example.ru", "password": ПАРОЛЬ}
    data.update(kwargs)
    # Второй ввод пароля по умолчанию совпадает с первым
    data.setdefault("password2", data["password"])
    return data


@override_settings(**НАСТРОЙКИ)
class ПокупательТест(TestCase):

    def setUp(self):
        cache.clear()

    def войти(self, email="anna@example.ru", password=ПАРОЛЬ, next=None, **extra):
        адрес = reverse("shop:login")
        if next is not None:
            адрес += "?next=" + quote(next, safe="")
        return self.client.post(адрес, dict(email=email, password=password, **extra))

    def зарегистрироваться(self, **kwargs):
        """Анкета и код из письма — как человек."""
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("shop:register"), анкета(**kwargs))
        код = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        return self.client.post(reverse("shop:register_confirm"), {"code": код})

    def test_регистрация_записывает_в_базу_и_впускает(self):
        ответ = self.client.post(reverse("shop:register"), анкета(email="Anna@Example.ru"))
        # До кода из письма аккаунта нет
        self.assertRedirects(ответ, reverse("shop:register_confirm"), fetch_redirect_response=False)
        self.assertFalse(User.objects.exists())
        ответ = self.зарегистрироваться(email="Anna@Example.ru")
        self.assertRedirects(ответ, reverse("shop:account"), fetch_redirect_response=False)
        user = User.objects.get(email="anna@example.ru")
        self.assertEqual((user.username, user.first_name, user.last_name),
                         ("anna@example.ru", "Анна", "Петрова"))
        self.assertEqual(user.profile.phone, "+7 926 712 12 76")
        self.assertFalse(user.is_staff)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        if connection.vendor == "postgresql":
            # Представление site_users есть только в PostgreSQL (main/db_views.py)
            with connection.cursor() as cursor:
                cursor.execute("SELECT phone FROM site_users WHERE email = %s",
                               ["anna@example.ru"])
                self.assertEqual(cursor.fetchone(), ("+7 926 712 12 76",))

    def test_занятая_почта_не_выдаёт_себя(self):
        покупатель()
        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.client.post(reverse("shop:register"), анкета(email="ANNA@example.ru"))
        # Ответ тот же, что для свободной почты, а владельцу — письмо «войдите»
        self.assertRedirects(ответ, reverse("shop:register_confirm"), fetch_redirect_response=False)
        self.assertNotContains(self.client.get(reverse("shop:register_confirm")), "занята")
        self.assertEqual(mail.outbox[-1].to, ["anna@example.ru"])
        self.assertIsNone(re.search(r"\b\d{6}\b", mail.outbox[-1].body))
        for код in ("000000", "123456"):
            self.client.post(reverse("shop:register_confirm"), {"code": код})
        self.assertEqual(User.objects.count(), 1)

    def test_код_неверный_устаревший_и_пять_попыток(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("shop:register"), анкета())
        код = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        неверный = "%06d" % ((int(код) + 1) % 1_000_000)
        for _ in range(5):
            self.client.post(reverse("shop:register_confirm"), {"code": неверный})
        # Попытки кончились — не помогает и верный код
        self.client.post(reverse("shop:register_confirm"), {"code": код})
        self.assertFalse(User.objects.exists())

    def test_писем_на_один_адрес_не_больше_пяти_в_час(self):
        for _ in range(8):
            self.client.cookies.clear()
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse("shop:register"), анкета())
        self.assertEqual(len(mail.outbox), 5)

    def test_слабый_пароль_не_принимается(self):
        for пароль in ("кот12", "1234567890123", "anna@example.ru1", "qwerty"):
            with self.subTest(пароль=пароль):
                self.client.post(reverse("shop:register"), анкета(password=пароль))
                self.assertFalse(User.objects.filter(email="anna@example.ru").exists())

    def test_вход_по_почте_и_выход(self):
        user = покупатель()
        ответ = self.войти(email="ANNA@example.ru")
        self.assertRedirects(ответ, reverse("shop:account"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        self.assertEqual(self.client.get(reverse("shop:logout")).status_code, 405)
        self.client.post(reverse("shop:logout"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_не_выходить_на_этом_устройстве(self):
        покупатель()
        self.войти(remember="on")
        self.assertFalse(self.client.session.get_expire_at_browser_close())

    def test_неверный_пароль_и_блокировка(self):
        покупатель()
        self.assertContains(self.войти(password="не-тот-пароль"), "Неверная почта или пароль")
        for _ in range(LOGIN_LIMIT_IP - 1):
            self.войти(password="не-тот-пароль")
        ответ = self.войти()  # в окно блокировки не пускаем и с верным паролем
        self.assertEqual(ответ.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_переход_после_входа_только_на_свой_сайт(self):
        покупатель()
        for чужой in ("//evil.example", "https://evil.example/", "/\\evil.example", "javascript:alert(1)"):
            with self.subTest(next=чужой):
                self.client.logout()
                self.assertEqual(self.войти(next=чужой)["Location"], reverse("shop:account"))
        self.client.logout()
        self.assertEqual(self.войти(next="/catalog/")["Location"], "/catalog/")

    def test_сотрудник_на_сайте_не_дольше_сессии_админки(self):
        User.objects.create_user("worker@example.ru", email="worker@example.ru",
                                 password=ПАРОЛЬ, is_staff=True)
        self.войти(email="worker@example.ru", remember="on")
        self.assertLessEqual(self.client.session.get_expiry_age(), ADMIN_SESSION_AGE)

    def test_кабинет_только_после_входа(self):
        for имя in ("account", "account_orders", "account_profile"):
            with self.subTest(имя=имя):
                ответ = self.client.get(reverse("shop:" + имя))
                self.assertEqual(ответ.status_code, 302)
                self.assertTrue(ответ["Location"].startswith(reverse("shop:login")))

    def test_личные_данные_сохраняются_и_логин_следует_за_почтой(self):
        user = покупатель()
        self.client.force_login(user)
        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.client.post(reverse("shop:account_profile"), {
                "first_name": "Анна", "last_name": "<b>Петрова</b>", "email": "new@example.ru",
                "phone": "+7 999 111 22 33", "birthday": "31.12.1998", "password": ПАРОЛЬ})
        self.assertRedirects(ответ, reverse("shop:account_email_confirm"),
                             fetch_redirect_response=False)
        user.refresh_from_db()
        # Имя и дата сохранились сразу, почта — только после кода
        self.assertEqual((user.last_name, user.email), ("<b>Петрова</b>", "anna@example.ru"))
        self.assertEqual(mail.outbox[-1].to, ["new@example.ru"])
        код = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.client.post(reverse("shop:account_email_confirm"), {"code": код})
        self.assertRedirects(ответ, reverse("shop:account_profile"), fetch_redirect_response=False)
        self.assertEqual(mail.outbox[-1].to, ["anna@example.ru"])   # прежний адрес предупреждён
        user.refresh_from_db()
        self.assertEqual((user.username, user.email), ("new@example.ru", "new@example.ru"))
        self.assertEqual(str(user.profile.birthday), "1998-12-31")
        self.assertNotContains(self.client.get(reverse("shop:account_profile")), "<b>Петрова</b>")
        # Прежняя почта освободилась для новой регистрации
        self.client.logout()
        self.зарегистрироваться(name="Другая Анна")
        self.assertTrue(User.objects.filter(email="anna@example.ru").exists())

    def test_почту_не_сменить_без_текущего_пароля(self):
        # По почте восстанавливают пароль. Без этой проверки тот, кто сел за
        # чужое устройство с открытым сайтом, увёл бы учётную запись целиком.
        user = покупатель()
        self.client.force_login(user)
        анкета_ = {"first_name": "Анна", "last_name": "Петрова", "email": "thief@example.ru",
                   "phone": "+7 926 000 00 00"}
        from .admin_site import login_user_key

        ключ = login_user_key(user.username)
        for пароль, ответ_сайта in (("", "введите текущий пароль"),
                                    ("не-тот-пароль", "Неверный пароль — почта не изменена")):
            with self.subTest(пароль=пароль), self.captureOnCommitCallbacks(execute=True):
                ответ = self.client.post(reverse("shop:account_profile"),
                                         dict(анкета_, password=пароль))
                self.assertContains(ответ, ответ_сайта)
        # Пустое поле — не попытка входа, неверный пароль — попытка
        self.assertEqual(cache.get(ключ), 1)
        self.assertFalse(mail.outbox, "код ушёл на чужой адрес без пароля")
        user.refresh_from_db()
        self.assertEqual((user.email, user.last_name), ("anna@example.ru", ""))
        # Имя, телефон и дату по-прежнему меняют без пароля
        ответ = self.client.post(reverse("shop:account_profile"),
                                 dict(анкета_, email="anna@example.ru"))
        self.assertRedirects(ответ, reverse("shop:account_profile"), fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertEqual(user.last_name, "Петрова")

    def test_перебор_пароля_через_смену_почты_блокируется(self):
        from .admin_site import LOGIN_LIMIT_USER, login_user_key

        user = покупатель()
        self.client.force_login(user)
        анкета_ = {"email": "thief@example.ru", "password": "не-тот-пароль"}
        ключ = login_user_key(user.username)
        # Неверный пароль здесь считается вместе с неудачными входами
        self.client.post(reverse("shop:account_profile"), анкета_)
        self.assertEqual(cache.get(ключ), 1)
        # Предел исчерпан — дальше не пускает даже верный пароль, как на входе
        cache.set(ключ, LOGIN_LIMIT_USER, 900)
        with self.captureOnCommitCallbacks(execute=True):
            ответ = self.client.post(reverse("shop:account_profile"),
                                     dict(анкета_, password=ПАРОЛЬ))
        self.assertContains(ответ, "Слишком много неверных попыток")
        self.assertFalse(mail.outbox)

    def test_начатую_без_пароля_или_давно_смену_почты_не_подтвердить(self):
        from . import email_codes

        user = покупатель()
        self.client.force_login(user)
        ключ = email_codes._session_key(email_codes.CHANGE_EMAIL)

        def начать():
            mail.outbox.clear()
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse("shop:account_profile"),
                                 {"email": "new@example.ru", "password": ПАРОЛЬ})
            return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

        def испортить(правка):
            session = self.client.session
            запись = session[ключ]
            правка(запись["payload"])
            session[ключ] = запись
            session.save()

        # Запись без отметки «пароль проверен» — такую могли оставить до правки
        код = начать()
        испортить(lambda payload: payload.pop("password_ok"))
        ответ = self.client.post(reverse("shop:account_email_confirm"), {"code": код})
        self.assertRedirects(ответ, reverse("shop:account_profile"), fetch_redirect_response=False)
        # Запись старше часа
        код = начать()
        испортить(lambda payload: payload.update(started=payload["started"] - 3601))
        self.client.post(reverse("shop:account_email_confirm"), {"code": код})
        user.refresh_from_db()
        self.assertEqual(user.email, "anna@example.ru")
        # Свежая и с паролем — подтверждается
        код = начать()
        self.client.post(reverse("shop:account_email_confirm"), {"code": код})
        user.refresh_from_db()
        self.assertEqual(user.email, "new@example.ru")

    def test_сотрудник_без_почты_не_привяжет_её_без_пароля(self):
        # Тот самый путь к панели: чужая почта → «Забыли пароль?» → вход в панель
        worker = User.objects.create_user("zakazchik", password=ПАРОЛЬ, is_staff=True)
        self.client.force_login(worker)
        ответ = self.client.post(reverse("shop:account_profile"), {"email": "thief@example.ru"})
        self.assertContains(ответ, "введите текущий пароль")
        self.assertFalse(mail.outbox)
        worker.refresh_from_db()
        self.assertEqual(worker.email, "")

    def test_сотрудник_входит_на_сайте_по_логину(self):
        User.objects.create_user("zakazchik", password=ПАРОЛЬ, is_staff=True)
        ответ = self.client.post(reverse("shop:login"), {"email": "zakazchik", "password": ПАРОЛЬ})
        self.assertRedirects(ответ, reverse("shop:account"), fetch_redirect_response=False)
        # Кнопка «Панель управления» теперь на виду
        self.assertContains(self.client.get(reverse("shop:account_profile")),
                            reverse("shop:admin_enter"))
        # Неверный пароль отвечает так же, как неизвестная почта
        self.client.post(reverse("shop:logout"))
        ответ = self.client.post(reverse("shop:login"), {"email": "zakazchik", "password": "нет"})
        self.assertContains(ответ, "Неверная почта или пароль")

    def test_дата_рождения_календарём(self):
        user = покупатель()
        self.client.force_login(user)
        # Календарь браузера присылает дату как 1998-12-31 и так же её показывает
        self.client.post(reverse("shop:account_profile"),
                         {"email": "anna@example.ru", "birthday": "1998-12-31"})
        страница = self.client.get(reverse("shop:account_profile"))
        self.assertContains(страница, 'type="date"')
        self.assertContains(страница, 'value="1998-12-31"')
        # Будущая дата — ошибка, и введённое не пропадает
        ответ = self.client.post(reverse("shop:account_profile"),
                                 {"email": "anna@example.ru", "birthday": "2999-01-01"})
        self.assertContains(ответ, "Проверьте дату рождения")
        self.assertContains(ответ, 'value="2999-01-01"')

    def test_удаление_аккаунта_только_с_паролем(self):
        user = покупатель()
        self.client.force_login(user)
        self.client.post(reverse("shop:account_delete"), {"password": "не-тот-пароль"})
        self.assertTrue(User.objects.filter(pk=user.pk).exists())
        self.client.post(reverse("shop:account_delete"), {"password": ПАРОЛЬ})
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        self.assertFalse(Profile.objects.filter(user_id=user.pk).exists())

    def test_сотрудника_нельзя_удалить_с_сайта(self):
        worker = User.objects.create_user("worker", password=ПАРОЛЬ, is_staff=True)
        self.client.force_login(worker)
        self.client.post(reverse("shop:account_delete"), {"password": ПАРОЛЬ})
        self.assertTrue(User.objects.filter(pk=worker.pk).exists())


@override_settings(**НАСТРОЙКИ)
class СтраницаДоставкиТест(TestCase):

    def test_цены_доставки_из_админки(self):
        DeliveryMethod.objects.filter(name="Курьер по Москве").update(price=499, free_from=9000)
        ответ = self.client.get(reverse("shop:delivery"))
        self.assertContains(ответ, "499 ₽")
        self.assertContains(ответ, "бесплатно от 9000 ₽")
        # Способы оплаты — только те, что есть на оформлении
        self.assertContains(ответ, "При получении — наличными или картой")
        for нет in ("СБП", "Подели", "Сплит", "Долями", "примерк", "косметик"):
            self.assertNotContains(ответ, нет)


@override_settings(**НАСТРОЙКИ)
class ПарольПриРегистрацииТест(TestCase):
    """Второй ввод пароля, минимум 6 символов у покупателя и 10 у сотрудника,
    глазок «показать пароль» на всех формах, где пароль придумывают."""

    def setUp(self):
        cache.clear()

    def отправить(self, **kwargs):
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("shop:register"), анкета(**kwargs))

    def test_пароли_не_совпали(self):
        ответ = self.отправить(password="Ласточка-2026", password2="Ласточка-2025")
        self.assertEqual(ответ.status_code, 200)
        self.assertContains(ответ, "Пароли не совпадают")
        self.assertEqual(mail.outbox, [])            # письма с кодом нет

    def test_второй_ввод_обязателен(self):
        data = анкета()
        del data["password2"]
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("shop:register"), data)
        self.assertEqual(mail.outbox, [])

    def test_шесть_символов_покупателю_хватает(self):
        ответ = self.отправить(password="gt7Rq2")
        self.assertRedirects(ответ, reverse("shop:register_confirm"), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        ответ = self.отправить(password="gt7Rq")
        self.assertContains(ответ, "нужно не меньше 6 символов")

    def test_сотруднику_нужно_десять(self):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError
        сотрудник = User(username="worker", is_staff=True)
        with self.assertRaisesMessage(ValidationError, "не меньше 10 символов"):
            validate_password("gt7Rq2ab", user=сотрудник)
        validate_password("gt7Rq2ab", user=User(username="buyer"))   # покупателю можно

    def test_глазок_и_второе_поле_на_формах(self):
        страница = self.client.get(reverse("shop:register")).content.decode()
        # На странице регистрации две формы: своя и в шторке на всех страницах
        self.assertEqual(страница.count('name="password2"'), 2)
        self.assertEqual(страница.count('minlength="6"'), 4)
        self.assertNotIn('minlength="10"', страница)
        for поле in ("reg-password", "reg-password2", "drawer-reg-password", "drawer-reg-password2"):
            with self.subTest(поле=поле):
                self.assertIn('id="%s"' % поле, страница)
                self.assertIn('data-reveal="%s" hidden' % поле, страница)
        # Подпись не обёрнута вокруг кнопки: кнопка внутри <label> недопустима
        self.assertNotRegex(страница, r"(?s)<label[^>]*>(?:(?!</label>).)*data-reveal")

    def test_глазок_на_форме_нового_пароля(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        user = User.objects.create_user("anna@example.ru", email="anna@example.ru", password=ПАРОЛЬ)
        адрес = reverse("shop:password_reset_confirm", args=[
            urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)])
        страница = self.client.get(адрес, follow=True).content.decode()
        self.assertIn('data-reveal="reset-password1" hidden', страница)
        self.assertIn('data-match="reset-password1"', страница)
        self.assertIn('placeholder="Не короче 6 символов" minlength="6"', страница)

