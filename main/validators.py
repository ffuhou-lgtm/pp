# -*- coding: utf-8 -*-
"""
Проверки: загружаемые фотографии, видео товара, документ о вручении заказа
и длина пароля (в конце файла).

Фотографии.

ImageField сам по себе убеждается только в том, что файл — картинка.
Этого мало по трём причинам.

Размер. Ничто не мешает залить файл на полгигабайта и забить диск: Django
кладёт всё, что больше 2.5 МБ, во временный файл и размера не ограничивает.

«Архивная бомба». Картинка 30000×30000 весит пару мегабайт в PNG, но при
открытии разворачивается в память на 2.7 гигабайта — процесс падает, сайт
вместе с ним. Размеры поэтому читаем из заголовка, не открывая картинку.

Формат. Pillow откроет и TIFF, и BMP, и ICO, но браузер покажет не всё, а
AVIF и WebP из некоторых форматов собираются криво. Пускаем то, что
получается с камеры и из фоторедактора: JPEG, PNG, WebP.
"""

from django.core.exceptions import ValidationError
from PIL import Image

from . import videos

MAX_BYTES = 12 * 1024 * 1024        # 12 МБ на файл
MAX_PIXELS = 40_000_000             # 40 мегапикселей — с запасом для съёмки
MAX_SIDE = 10_000                   # ни одна сторона не длиннее
FORMATS = {"JPEG", "PNG", "WEBP"}


def validate_upload(value):
    """Проверяет вес, формат и размеры фотографии в пикселях."""
    # Файл уже лежит в хранилище — его проверили, когда загружали. Без этой
    # строки проверка срабатывала на каждом сохранении товара для каждой
    # старой фотографии: читала все файлы с диска, а если файл потерялся,
    # товар вообще нельзя было открыть на редактирование — ошибка 500.
    if getattr(value, "_committed", False):
        return

    if value.size > MAX_BYTES:
        raise ValidationError(
            "Файл «%s» весит %.1f МБ, а можно до %d МБ. Сожмите его."
            % (value.name, value.size / 1024 / 1024, MAX_BYTES // 1024 // 1024)
        )

    try:
        position = value.file.tell()
        value.file.seek(0)
        with Image.open(value.file) as probe:
            fmt = probe.format
            width, height = probe.size
        value.file.seek(position)
    except Exception:
        raise ValidationError("Файл «%s» не читается как фотография." % value.name)

    if fmt not in FORMATS:
        raise ValidationError(
            "Файл «%s» в формате %s. Загрузите JPEG, PNG или WebP."
            % (value.name, fmt or "неизвестном")
        )

    if width > MAX_SIDE or height > MAX_SIDE:
        raise ValidationError(
            "У файла «%s» слишком длинная сторона: %d×%d, можно до %d px."
            % (value.name, width, height, MAX_SIDE)
        )

    if width * height > MAX_PIXELS:
        raise ValidationError(
            "В файле «%s» слишком много точек: %d Мпикс, можно до %d."
            % (value.name, width * height // 1_000_000, MAX_PIXELS // 1_000_000)
        )


# --- Видео товара --------------------------------------------------------------
# 100 МБ: столько просила заказчица (её ролик весит 33 МБ). Больше не
# пускаем — диск сервера 20 ГБ, а на телефоне ролик идёт по мобильному трафику.
VIDEO_MAX_BYTES = 100 * 1024 * 1024


def validate_video(value):
    """Пускает только MP4 с видео H.264 — его показывает любой браузер.

    Смотрим внутрь файла, а не на расширение: переименованный .mov или
    .exe с припиской .mp4 не пройдут. Сам разбор — main/videos.py.
    """
    if getattr(value, "_committed", False):     # как у фото: уже проверен
        return

    if value.size > VIDEO_MAX_BYTES:
        raise ValidationError(
            "Видео «%s» весит %.1f МБ, а можно до %d МБ. Сожмите его или сократите."
            % (value.name, value.size / 1024 / 1024, VIDEO_MAX_BYTES // 1024 // 1024)
        )

    f = value.file
    position = f.tell()
    try:
        kind = videos.brand(f)
        tracks = set(videos.sample_entries(f, 0, value.size)) if kind else set()
    except Exception:
        kind, tracks = None, set()
    finally:
        f.seek(position)

    if kind is None:
        raise ValidationError("Файл «%s» не похож на видео MP4." % value.name)
    if kind == b"qt  ":
        raise ValidationError(
            "«%s» — видео QuickTime (MOV), так снимает айфон. Сохраните его как "
            "MP4 (H.264): в настройках камеры «Наиболее совместимый» или при "
            "экспорте из видеоредактора." % value.name
        )
    if tracks & videos.H264:
        return
    if tracks & (videos.HEVC | videos.AV1):
        raise ValidationError(
            "Видео «%s» сжато в HEVC или AV1 — его показывают не все браузеры. "
            "Сохраните его в H.264." % value.name
        )
    raise ValidationError("В файле «%s» не нашлось видео H.264." % value.name)


# --- Документ о вручении заказа --------------------------------------------------
def validate_proof(value):
    """Фото или скан подписанного листа курьера, накладной, расписки: JPEG, PNG, WebP или PDF.

    Фото проверяем так же, как фотографии товаров. PDF — по первым байтам:
    переименованный в .pdf чужой файл не пройдёт.
    """
    if getattr(value, "_committed", False):
        return
    if (value.name or "").lower().endswith(".pdf"):
        if value.size > MAX_BYTES:
            raise ValidationError("Файл «%s» весит %.1f МБ, а можно до %d МБ."
                                  % (value.name, value.size / 1024 / 1024,
                                     MAX_BYTES // 1024 // 1024))
        position = value.file.tell()
        value.file.seek(0)
        head = value.file.read(5)
        value.file.seek(position)
        if head != b"%PDF-":
            raise ValidationError("Файл «%s» не похож на PDF." % value.name)
        return
    validate_upload(value)


# --- Длина пароля ------------------------------------------------------------
class ДлинаПароля:
    """Не короче 6 символов у покупателя и 10 у сотрудника панели.

    Покупателю длинный пароль мешает зарегистрироваться, а его аккаунт
    защищают и другие правила: пароль не из словаря частых, не только цифры,
    не похож на имя и почту, перебор упирается в лимиты попыток, хранится
    пароль в Argon2. У сотрудника за паролем вся панель — ему 10.

    Подключается в AUTH_PASSWORD_VALIDATORS вместо стандартного
    MinimumLengthValidator: тот не различает покупателя и сотрудника.
    """

    def __init__(self, покупатель=6, сотрудник=10):
        self.покупатель = покупатель
        self.сотрудник = сотрудник

    def нужно(self, user=None):
        if user is not None and (getattr(user, "is_staff", False)
                                 or getattr(user, "is_superuser", False)):
            return self.сотрудник
        return self.покупатель

    def validate(self, password, user=None):
        n = self.нужно(user)
        if len(password) < n:
            raise ValidationError("Пароль слишком короткий: нужно не меньше %(n)d символов.",
                                  code="password_too_short", params={"n": n})

    def get_help_text(self):
        return "Пароль не короче %d символов (у сотрудников панели — %d)." % (
            self.покупатель, self.сотрудник)

