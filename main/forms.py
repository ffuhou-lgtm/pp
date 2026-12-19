# -*- coding: utf-8 -*-
"""
Формы покупателя: вход, регистрация, личные данные.

Логин покупателя — его почта: человек помнит почту, а не имя пользователя.
Имя пользователя в базе совпадает с почтой.
"""

import re
from datetime import date

from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from django.utils import timezone

PHONE = re.compile(r"^\+?[\d\s()-]{10,20}$")
# Имя пользователя в Django — до 150 символов, а у нас оно совпадает с почтой
EMAIL_MAX = 150
ПОЧТА_ЗАНЯТА = "Эта почта уже занята"


def найти_по_почте(email):
    """Учётная запись по почте или по логину, без учёта регистра."""
    User = get_user_model()
    email = (email or "").strip()
    if not email:
        return None
    return (User.objects.filter(email__iexact=email).order_by("pk").first()
            or User.objects.filter(username__iexact=email).order_by("pk").first())


def проверить_телефон(phone, required):
    phone = (phone or "").strip()
    if (phone or required) and not PHONE.match(phone):
        raise forms.ValidationError("Похоже на опечатку: проверьте номер")
    return phone


class LoginForm(forms.Form):
    # CharField, а не EmailField: сотрудник, чью учётную запись завели по
    # логину без почты, тоже входит через эту форму — иначе кнопку «Панель
    # управления» на сайте ему было бы не увидеть. Покупатель вводит почту.
    email = forms.CharField(label="Почта или логин", max_length=EMAIL_MAX)
    password = forms.CharField(label="Пароль", widget=forms.PasswordInput, strip=False)
    remember = forms.BooleanField(label="Не выходить на этом устройстве", required=False)

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user = None
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        email = (data.get("email") or "").strip().lower()
        password = data.get("password") or ""
        if not email or not password:
            return data
        найден = найти_по_почте(email)
        # authenticate зовём и для незнакомой почты: Django тогда всё равно
        # считает хеш пароля, и по времени ответа не понять, заведена ли почта.
        # Отключённую учётную запись он тоже не пускает.
        self.user = authenticate(self.request, username=найден.username if найден else email,
                                 password=password)
        if self.user is None:
            # Одно сообщение на оба случая: иначе форма подсказывала бы,
            # какие почты заведены на сайте.
            raise forms.ValidationError("Неверная почта или пароль")
        return data


class RegisterForm(forms.Form):
    name = forms.CharField(label="Имя и фамилия", max_length=150)
    phone = forms.CharField(label="Телефон", max_length=32)
    email = forms.EmailField(label="Электронная почта", max_length=EMAIL_MAX)
    password = forms.CharField(label="Пароль", widget=forms.PasswordInput, strip=False)
    # Второй ввод ловит опечатку: пароль при вводе не виден, а ошибиться в нём
    # значит сразу идти восстанавливать доступ
    password2 = forms.CharField(label="Пароль ещё раз", widget=forms.PasswordInput, strip=False)

    def clean_phone(self):
        return проверить_телефон(self.cleaned_data.get("phone"), required=True)

    def clean_email(self):
        # Занята ли почта, форма не говорит: это выяснится письмом
        # (main/email_codes.py), иначе по ответу узнавали бы, кто зарегистрирован
        return self.cleaned_data["email"].strip().lower()

    def clean(self):
        data = super().clean()
        password = data.get("password")
        password2 = data.get("password2")
        if password and password2 is not None and password != password2:
            self.add_error("password2", "Пароли не совпадают")
        if password:
            имя, _, фамилия = (data.get("name") or "").strip().partition(" ")
            email = data.get("email") or ""
            # Правила из настроек — не короче 6 знаков, не из словаря, не
            # только цифры — и ещё: пароль не похож на почту и имя.
            черновик = get_user_model()(username=email, email=email,
                                        first_name=имя, last_name=фамилия.strip())
            try:
                validate_password(password, user=черновик)
            except forms.ValidationError as ошибка:
                self.add_error("password", ошибка)
        return data

    def pending(self):
        """Что сохранить до подтверждения почты. Пароль — уже хешем."""
        data = self.cleaned_data
        return {"name": data["name"].strip(), "phone": data["phone"],
                "password": make_password(data["password"])}

    @staticmethod
    def create(email, pending):
        """Заводит учётную запись и профиль после подтверждения. None — почта занята."""
        from .models import Profile

        имя, _, фамилия = pending["name"].partition(" ")
        User = get_user_model()
        try:
            with transaction.atomic():
                user = User(username=email, email=email, first_name=имя,
                            last_name=фамилия.strip(), password=pending["password"])
                user.save()
                Profile.objects.create(user=user, phone=pending["phone"])
        except IntegrityError:
            # Почту успели занять, пока шло подтверждение: вторую запись
            # остановит уникальность логина в базе
            return None
        return user


class ProfileForm(forms.Form):
    first_name = forms.CharField(label="Имя", max_length=150, required=False)
    last_name = forms.CharField(label="Фамилия", max_length=150, required=False)
    email = forms.EmailField(label="Электронная почта", max_length=EMAIL_MAX)
    phone = forms.CharField(label="Телефон", max_length=32, required=False)
    birthday = forms.DateField(label="Дата рождения", required=False,
                               input_formats=["%d.%m.%Y", "%Y-%m-%d"])
    # Нужен только при смене почты. По почте восстанавливают пароль: без
    # этой проверки тот, кто сел за чужое устройство с открытым сайтом,
    # переписал бы почту на свою, сбросил пароль и получил учётную запись
    # целиком — у сотрудника вместе с панелью управления.
    password = forms.CharField(label="Текущий пароль", widget=forms.PasswordInput,
                               strip=False, required=False)

    def __init__(self, *args, user, locked=False, **kwargs):
        self.user = user
        # Слишком много неверных паролей подряд: проверку не делаем вовсе
        self.locked = locked
        self.wrong_password = False
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        email = data.get("email")
        if email and email != (self.user.email or "").lower():
            пароль = data.get("password") or ""
            if self.locked:
                self.add_error("password", "Слишком много неверных попыток. Попробуйте позже.")
            elif not пароль:
                # Поле просто не заметили: попыткой входа это не считаем
                self.add_error("password", "Чтобы сменить почту, введите текущий пароль")
            elif not self.user.check_password(пароль):
                self.wrong_password = True
                self.add_error("password", "Неверный пароль — почта не изменена")
        return data

    def clean_phone(self):
        return проверить_телефон(self.cleaned_data.get("phone"), required=False)

    def clean_email(self):
        # Новая почта начнёт работать после кода из письма (main/email_codes.py)
        return self.cleaned_data["email"].strip().lower()

    @property
    def new_email(self):
        """Новая почта, которую ещё нужно подтвердить, или None."""
        email = self.cleaned_data["email"]
        return None if email == (self.user.email or "").lower() else email

    def clean_birthday(self):
        день = self.cleaned_data.get("birthday")
        if день and not (date(1900, 1, 1) <= день <= timezone.localdate()):
            raise forms.ValidationError("Проверьте дату рождения")
        return день

    def save(self):
        """Сохраняет имя, телефон и дату рождения. Почту меняет change_email."""
        from .models import Profile

        data = self.cleaned_data
        user = self.user
        user.first_name = data["first_name"]
        user.last_name = data["last_name"]
        with transaction.atomic():
            user.save(update_fields=["first_name", "last_name"])
            profile, _ = Profile.objects.get_or_create(user=user)
            profile.phone = data["phone"]
            profile.birthday = data["birthday"]
            profile.save(update_fields=["phone", "birthday"])


def change_email(user, email):
    """Ставит подтверждённую почту. False — её успели занять."""
    занята = найти_по_почте(email)
    if занята is not None and занята.pk != user.pk:
        return False
    fields = ["email"]
    # Логин покупателя — его почта, меняем их вместе: иначе прежняя почта
    # осталась бы логином и считалась занятой для новых регистраций.
    # У сотрудников логин свой, его не трогаем.
    if not user.is_staff and user.username.lower() == (user.email or "").lower():
        user.username = email
        fields.append("username")
    user.email = email
    try:
        with transaction.atomic():
            user.save(update_fields=fields)
    except IntegrityError:
        user.refresh_from_db()
        return False
    return True


class ContactForm(forms.Form):
    """«Напишите нам» на странице контактов."""

    first_name = forms.CharField(label="Имя", max_length=80)
    last_name = forms.CharField(label="Фамилия", max_length=80)
    email = forms.EmailField(label="Почта для ответа")
    phone = forms.CharField(label="Телефон", max_length=32, required=False)
    subject = forms.CharField(label="Тема", max_length=120)
    message = forms.CharField(label="Сообщение", max_length=1000)
    # Ловушка для роботов: поле скрыто, человек его не заполнит
    website = forms.CharField(required=False)

    def clean_phone(self):
        return проверить_телефон(self.cleaned_data.get("phone"), required=False)

    def clean_subject(self):
        # Тема уходит в заголовок письма — переводам строк там не место
        return " ".join(self.cleaned_data["subject"].split())
