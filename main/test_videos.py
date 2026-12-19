# -*- coding: utf-8 -*-
"""
Видео товара: проверка файла, вычистка места съёмки, вывод на странице,
таблица в карточке товара и права заказчицы.

Настоящих роликов в тестах нет: MP4 собирается из «коробок» вручную —
ровно тех, что читает main/videos.py.
"""

import os
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Category, Product, ProductPhoto, ProductSize, ProductVideo
from .tests import НАСТРОЙКИ, в_админку, картинка, менеджер_каталога
from .validators import validate_video

МЕСТО = b"+55.7558+037.6173/"     # так айфон пишет координаты (©xyz)


def коробка(kind, payload=b""):
    return (8 + len(payload)).to_bytes(4, "big") + kind + payload


def ролик(codec=b"avc1", brand=b"isom", место=МЕСТО):
    stsd = коробка(b"stsd", b"\0\0\0\0" + (1).to_bytes(4, "big") + коробка(codec, b"\0" * 78))
    trak = коробка(b"trak", коробка(b"mdia", коробка(b"minf", коробка(b"stbl", stsd))))
    udta = коробка(b"udta", коробка(b"\xa9xyz", место))
    return (коробка(b"ftyp", brand + b"\0\0\0\0" + brand)
            + коробка(b"moov", trak + udta)
            + коробка(b"mdat", b"\1" * 64))


def файл(data=None, name="clip.mp4"):
    return SimpleUploadedFile(name, ролик() if data is None else data)


class ПроверкаВидеоТест(TestCase):

    def ошибка(self, upload):
        with self.assertRaises(ValidationError) as caught:
            validate_video(upload)
        return " ".join(caught.exception.messages)

    def test_mp4_h264_принимается(self):
        validate_video(файл())

    def test_mov_с_айфона_не_принимается(self):
        self.assertIn("QuickTime", self.ошибка(файл(ролик(brand=b"qt  "), "IMG_0001.mov")))

    def test_hevc_не_принимается(self):
        self.assertIn("H.264", self.ошибка(файл(ролик(codec=b"hvc1"))))

    def test_не_видео_не_принимается(self):
        # Картинка с припиской .mp4 — по содержимому видно, что это не ролик
        self.assertIn("не похож на видео",
                      self.ошибка(SimpleUploadedFile("clip.mp4", картинка().read())))
        self.assertIn("не похож на видео", self.ошибка(файл(b"\0" * 10)))

    def test_mp4_без_видеодорожки(self):
        self.assertIn("не нашлось видео", self.ошибка(файл(ролик(codec=b"mp4a"))))

    def test_слишком_большой(self):
        with mock.patch("main.validators.VIDEO_MAX_BYTES", 100):
            self.assertIn("можно до", self.ошибка(файл()))

    def test_ролик_заказчицы_33_мб_проходит(self):
        # Вес берётся из .size: настоящие 33 МБ в тест не кладём
        ролик_33 = файл()
        ролик_33.size = 33 * 1024 * 1024
        validate_video(ролик_33)
        ролик_101 = файл()
        ролик_101.size = 101 * 1024 * 1024
        self.assertIn("можно до 100 МБ", self.ошибка(ролик_101))


@override_settings(**НАСТРОЙКИ)
class ВидеоТовараТест(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.платье = Product.objects.create(
            name="Платье изо льна", category=Category.objects.get(slug="dress"),
            price=5400, is_published=True,
        )
        ProductSize.objects.create(product=cls.платье, label="M", stock=2)
        ProductPhoto.objects.create(product=cls.платье, image=картинка())

    def test_место_съёмки_стирается(self):
        видео = ProductVideo.objects.create(product=self.платье, file=файл())
        self.assertTrue(видео.file.name.startswith("videos/%s/" % self.платье.slug))
        with open(видео.file.path, "rb") as f:
            data = f.read()
        self.assertNotIn(МЕСТО, data)
        # Длина та же: ссылки внутри файла на кадры не сдвинулись
        self.assertEqual(len(data), len(ролик()))
        # И ролик по-прежнему проходит проверку
        validate_video(SimpleUploadedFile("clip.mp4", data))

    def test_удалённый_ролик_стирается_с_диска(self):
        видео = ProductVideo.objects.create(product=self.платье, file=файл(),
                                            poster=картинка())
        пути = [видео.file.path, видео.poster.path]
        with self.captureOnCommitCallbacks(execute=True):
            видео.delete()
        for путь in пути:
            self.assertFalse(os.path.exists(путь))

    def test_замена_ролика_стирает_старый(self):
        видео = ProductVideo.objects.create(product=self.платье, file=файл())
        старый = видео.file.path
        видео.file = файл()
        with self.captureOnCommitCallbacks(execute=True):
            видео.save()
        self.assertFalse(os.path.exists(старый))
        self.assertTrue(os.path.exists(видео.file.path))

    def test_ролик_на_странице_товара(self):
        адрес = self.платье.get_absolute_url()
        self.assertNotContains(self.client.get(адрес), "data-product-video")
        видео = ProductVideo.objects.create(product=self.платье, file=файл())
        ответ = self.client.get(адрес)
        self.assertContains(ответ, 'src="%s"' % видео.file.url)
        self.assertContains(ответ, "data-product-video")
        # Без обложки грузим только начало файла — виден первый кадр
        self.assertContains(ответ, 'preload="metadata"')
        # Без скрипта — обычные кнопки браузера, ролик идёт без звука
        self.assertRegex(ответ.content.decode(),
                         r"<video [^>]*muted loop playsinline controls data-product-video")

    def test_с_обложкой_ролик_не_качается_заранее(self):
        видео = ProductVideo.objects.create(product=self.платье, file=файл(),
                                            poster=картинка())
        ответ = self.client.get(self.платье.get_absolute_url())
        self.assertContains(ответ, 'poster="%s" preload="none"' % видео.poster.url)

    def test_заказчица_видит_таблицу_видео(self):
        заказчица = менеджер_каталога()
        for право in ("view", "add", "change", "delete"):
            self.assertTrue(заказчица.has_perm("main.%s_productvideo" % право), право)
        в_админку(self.client, заказчица)
        ответ = self.client.get(reverse("admin:main_product_change", args=[self.платье.pk]))
        self.assertContains(ответ, "3. Фотографии и видео")
        self.assertContains(ответ, 'name="videos-TOTAL_FORMS"')
        html = ответ.content.decode()
        # Таблица видео — в шаге с фото, до размеров
        self.assertLess(html.index('name="videos-TOTAL_FORMS"'), html.index("5. Размеры"))
