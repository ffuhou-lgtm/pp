# -*- coding: utf-8 -*-
"""
Тексты сайта из админки: «Тексты сайта».

    python manage.py test main

Проверяется главное обещание: заказчица меняет текст в панели — он тут же
меняется на странице; сломать вёрстку или подсунуть скрипт текстом нельзя.
"""

import re

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from . import texts
from .models import SiteText
from .tests import НАСТРОЙКИ, в_админку

ПАРОЛЬ = "Ласточка-на-проводе-2026"


def текст(key, value):
    """Правка текста так, как её сохранит админка: с проверкой."""
    row = SiteText.objects.get(key=key)
    row.text = value
    row.full_clean()
    row.save()
    return row


@override_settings(**НАСТРОЙКИ)
class ТекстыНаСайтеТест(TestCase):

    def test_все_тексты_заведены_в_базе(self):
        self.assertEqual(set(SiteText.objects.values_list("key", flat=True)), set(texts.ИСХОДНЫЕ))
        phone = SiteText.objects.get(key="phone")
        self.assertEqual((phone.text, phone.kind, phone.page), ("+7 (499) 744 06 72", "phone", "common"))

    def test_ключи_в_шаблонах_есть_в_реестре(self):
        # Опечатка в ключе не падает, а молча даёт пустое место — ловим её здесь
        ключ = re.compile(r"\btxt\.([a-z0-9_]+)")
        найдено = set()
        for путь in (settings.BASE_DIR / "templates").rglob("*"):
            if путь.suffix not in (".html", ".txt"):
                continue
            for имя in ключ.findall(путь.read_text(encoding="utf-8")):
                найдено.add(имя)
                основа = имя[:-5] if имя.endswith("_href") else имя
                with self.subTest(шаблон=путь.name, ключ=имя):
                    self.assertIn(основа, texts.ИСХОДНЫЕ)
        # И обратное: текст, который есть в админке, где-то да показывается
        в_коде = {"home_new_eyebrow", "home_new_title", "home_women_eyebrow", "home_women_title",
                  "home_men_eyebrow", "home_men_title"}   # их читает views.home
        for key in texts.ИСХОДНЫЕ:
            with self.subTest(текст=key):
                self.assertIn(key, найдено | в_коде)

    def test_исходные_тексты_на_своих_местах(self):
        главная = self.client.get(reverse("shop:home"))
        self.assertContains(главная, "Вышивка шёлковой нитью, шов, который не стыдно показать с изнанки")
        self.assertContains(главная, "320 г/м²")
        self.assertContains(главная, "Одежда, сшитая в Москве: ткани из Италии и Франции")
        self.assertContains(главная, 'href="tel:+74997440672">+7 (499) 744 06 72</a>')
        self.assertContains(главная, 'href="mailto:info@goto.com">info@goto.com</a>')
        о_бренде = self.client.get(reverse("shop:about"))
        self.assertContains(о_бренде, "Одежда, которая переживёт сезон")
        self.assertContains(о_бренде, "<p>В главном офисе рождаются концепции и образы.")
        self.assertContains(о_бренде, "Греческая фурнитура")
        self.assertContains(self.client.get(reverse("shop:catalog")), "Осень — зима 2026")

    def test_правка_сразу_видна_на_сайте(self):
        текст("footer_pitch", "Шьём в Москве с 2019 года.")
        текст("phone", "+7 (495) 123-45-67")
        текст("email", "hello@goldentomorrow.ru")
        текст("company_name", "ИП Иванова А. А.")
        текст("about_title", "Одежда на годы")
        текст("about_story_text", "Первый абзац.\n\nВторой абзац.")
        текст("season", "Весна — лето 2027")
        текст("home_fact3_value", "Офис")
        текст("meta_description", "Одежда GOLDENTOMORROW из Москвы.")

        главная = self.client.get(reverse("shop:home"))
        self.assertContains(главная, "Шьём в Москве с 2019 года.")
        self.assertNotContains(главная, "греческая фурнитура, вышивка шёлковой нитью. Каждое")
        self.assertContains(главная, 'href="tel:+74951234567">+7 (495) 123-45-67</a>')
        self.assertContains(главная, 'href="mailto:hello@goldentomorrow.ru"')
        self.assertContains(главная, "© <span data-year>2026</span> ИП Иванова А. А.")
        self.assertContains(главная, "<span>Весна — лето 2027</span>")
        self.assertContains(главная, '<span class="facts__value">Офис</span>')
        self.assertContains(главная, 'name="description" content="Одежда GOLDENTOMORROW из Москвы."')

        о_бренде = self.client.get(reverse("shop:about"))
        self.assertContains(о_бренде, "Одежда на годы")
        self.assertContains(о_бренде, "<p>Первый абзац.</p>")
        self.assertContains(о_бренде, "<p>Второй абзац.</p>")

        self.assertContains(self.client.get(reverse("shop:catalog")), "Весна — лето 2027")
        контакты = self.client.get(reverse("shop:contacts"))
        self.assertContains(контакты, "ИП Иванова А. А.")
        self.assertContains(контакты, "+7 (495) 123-45-67")
        # В оферте реквизиты из договора с банком, их проверяет test_payment_page
        for имя in ("privacy", "terms"):
            with self.subTest(страница=имя):
                ответ = self.client.get(reverse("shop:%s" % имя))
                self.assertContains(ответ, "ИП Иванова А. А.")
                self.assertNotContains(ответ, "Смарт Цифровые Решения")

    def test_пустой_текст_убирает_строку(self):
        текст("phone_free", "")
        текст("footer_pitch", "")
        текст("about_craft_2_term", "")
        текст("home_fact1_value", "")
        контакты = self.client.get(reverse("shop:contacts"))
        self.assertNotContains(контакты, "бесплатно по России")
        self.assertNotContains(контакты, 'href="tel:"')
        главная = self.client.get(reverse("shop:home"))
        self.assertNotContains(главная, "colophon__pitch")
        self.assertNotContains(главная, "320 г/м²")
        о_бренде = self.client.get(reverse("shop:about"))
        self.assertNotContains(о_бренде, "Молнии, кнопки и пуговицы")
        self.assertContains(о_бренде, "Вышивка шёлком")

    def test_разметка_в_тексте_не_исполняется(self):
        текст("footer_pitch", '<script>alert(1)</script><a href="https://evil.example">клик</a>')
        текст("about_story_text", "<img src=x onerror=alert(1)>")
        текст("company_name", '"><script>alert(2)</script>')
        главная = self.client.get(reverse("shop:home")).content.decode()
        self.assertNotIn("<script>alert", главная)
        self.assertNotIn('<a href="https://evil.example">', главная)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", главная)
        о_бренде = self.client.get(reverse("shop:about")).content.decode()
        self.assertNotIn("<img src=x", о_бренде)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", о_бренде)

    def test_список_оплаты_построчно_и_свой_блок(self):
        текст("delivery_pay_list", "Наличными при получении\n\n  Картой курьеру \n")
        текст("delivery_extra_title", "Примерка")
        текст("delivery_extra_text", "Примерить можно в офисе.")
        ответ = self.client.get(reverse("shop:delivery"))
        self.assertContains(ответ, "<li>Наличными при получении</li>")
        self.assertContains(ответ, "<li>Картой курьеру</li>")
        self.assertNotContains(ответ, "Яндекс Сплит")
        self.assertContains(ответ, "<h3>Примерка</h3>")
        self.assertContains(ответ, "<p>Примерить можно в офисе.</p>")
        # Про бронь в магазине сайт больше не пишет: такой услуги нет
        self.assertNotContains(ответ, "Бронь")

    def test_ссылка_позвонить_только_из_цифр(self):
        self.assertEqual(texts.tel_href("8 800 333-22-55"), "tel:+78003332255")
        self.assertEqual(texts.tel_href("+7 (499) 744 06 72"), "tel:+74997440672")
        self.assertEqual(texts.tel_href("+375 29 123-45-67"), "tel:+375291234567")
        self.assertEqual(texts.tel_href("javascript:alert(1)"), "tel:1")
        self.assertEqual(texts.tel_href(""), "")

    def test_строки_нет_в_базе_берётся_исходный_текст(self):
        SiteText.objects.filter(key="about_title").delete()
        self.assertContains(self.client.get(reverse("shop:about")), "Одежда, которая переживёт сезон")
        texts.sync()
        self.assertTrue(SiteText.objects.filter(key="about_title").exists())

    def test_синхронизация_не_затирает_правки(self):
        текст("about_title", "Своё название")
        SiteText.objects.filter(key="about_title").update(label="старая подпись")
        SiteText.objects.create(key="gone", page="home", label="лишний", text="x")
        texts.sync()
        row = SiteText.objects.get(key="about_title")
        self.assertEqual((row.text, row.label), ("Своё название", "Заголовок страницы"))
        self.assertFalse(SiteText.objects.filter(key="gone").exists())

    def test_страница_читает_тексты_одним_запросом(self):
        # На главной тексты читают и view (заголовки блоков), и шаблон — запрос один
        for имя in ("home", "about", "contacts"):
            with self.subTest(страница=имя), CaptureQueriesContext(connection) as запросы:
                self.client.get(reverse("shop:%s" % имя))
            к_текстам = [q for q in запросы.captured_queries if "main_sitetext" in q["sql"]]
            self.assertEqual(len(к_текстам), 1, имя)


@override_settings(**НАСТРОЙКИ)
class ТекстыВАдминкеТест(TestCase):

    def setUp(self):
        cache.clear()
        self.менеджер = User.objects.create_user("manager", password=ПАРОЛЬ, is_staff=True)
        self.менеджер.groups.add(Group.objects.get(name="Менеджер каталога"))
        в_админку(self.client, self.менеджер)
        self.список = reverse("admin:main_sitetext_changelist")

    def сохранить_список(self, page, **правки):
        """Правит тексты прямо в списке, как это делает заказчица."""
        ответ = self.client.get(self.список, {"page__exact": page})
        formset = ответ.context["cl"].formset
        data = {"_save": "Сохранить"}
        for name in formset.management_form.fields:
            data[formset.management_form.add_prefix(name)] = formset.management_form[name].value()
        for form in formset.forms:
            data[form.add_prefix("id")] = form.instance.pk
            data[form.add_prefix("text")] = правки.get(form.instance.key, form.instance.text)
        return self.client.post(self.список + "?page__exact=" + page, data, follow=True)

    def test_кнопка_на_главной_и_список_по_страницам(self):
        главная = self.client.get(reverse("admin:index"))
        self.assertContains(главная, "Тексты сайта")
        self.assertContains(главная, self.список)
        ответ = self.client.get(self.список, {"page__exact": "footer"})
        self.assertContains(ответ, "Текст о бренде под названием")
        self.assertNotContains(ответ, "Заголовок страницы")   # это «О бренде»

    def test_правка_в_списке_доходит_до_сайта(self):
        ответ = self.сохранить_список("about", about_title="Одежда на годы",
                                      about_quote="Носите с удовольствием.")
        self.assertEqual(ответ.status_code, 200)
        self.assertEqual(SiteText.objects.get(key="about_title").text, "Одежда на годы")
        self.client.logout()
        страница = self.client.get(reverse("shop:about"))
        self.assertContains(страница, "Одежда на годы")
        self.assertContains(страница, "Носите с удовольствием.")
        self.assertNotContains(страница, "Одежда, которая переживёт сезон")

    def test_телефон_и_почта_проверяются(self):
        ответ = self.сохранить_список("common", phone="позвоните нам", email="не почта")
        self.assertContains(ответ, "Телефон — только цифры")
        self.assertContains(ответ, "Проверьте адрес почты")
        self.assertEqual(SiteText.objects.get(key="phone").text, "+7 (499) 744 06 72")
        self.assertEqual(SiteText.objects.get(key="email").text, "info@goto.com")

    def test_строка_без_переносов_и_предел_длины(self):
        self.сохранить_список("about", about_title="Одежда\nна   годы")
        self.assertEqual(SiteText.objects.get(key="about_title").text, "Одежда на годы")
        ответ = self.сохранить_список("about", about_title="я" * 301)
        self.assertContains(ответ, "Слишком длинно")
        self.assertEqual(SiteText.objects.get(key="about_title").text, "Одежда на годы")

    def test_карточка_текста_и_возврат_исходного(self):
        row = SiteText.objects.get(key="footer_pitch")
        карточка = self.client.get(reverse("admin:main_sitetext_change", args=[row.pk]))
        self.assertContains(карточка, "Подвал")
        self.assertContains(карточка, "Исходный текст")
        self.client.post(reverse("admin:main_sitetext_change", args=[row.pk]),
                         {"text": "Новый текст подвала", "_save": "Сохранить"})
        row.refresh_from_db()
        self.assertEqual(row.text, "Новый текст подвала")
        self.client.post(self.список, {"action": "вернуть_исходный", "_selected_action": [row.pk],
                                       "form-TOTAL_FORMS": "0", "form-INITIAL_FORMS": "0"})
        row.refresh_from_db()
        self.assertEqual(row.text, texts.ИСХОДНЫЕ["footer_pitch"].default)

    def test_добавить_и_удалить_текст_нельзя(self):
        row = SiteText.objects.get(key="footer_pitch")
        self.assertEqual(self.client.get(reverse("admin:main_sitetext_add")).status_code, 403)
        ответ = self.client.post(reverse("admin:main_sitetext_delete", args=[row.pk]), {"post": "yes"})
        self.assertEqual(ответ.status_code, 403)
        self.assertTrue(SiteText.objects.filter(pk=row.pk).exists())
        список = self.client.get(self.список)
        self.assertNotContains(список, 'value="delete_selected"')
