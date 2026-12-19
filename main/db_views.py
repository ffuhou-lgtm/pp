# -*- coding: utf-8 -*-
"""
Представление site_users — пользователи сайта и админки для pgAdmin 4.

Django хранит пользователей в таблице auth_user, а их группы — ещё в двух
таблицах. Чтобы в pgAdmin не склеивать их руками, есть представление:
одна строка на пользователя, группы через запятую, без хешей паролей.

    gddb → Schemas → public → Views → site_users → View/Edit Data → All Rows

Представление только для чтения. Пользователей, пароли и права меняют
в админке сайта: запись в обход Django пароль не зашифрует.

Почему не миграция. PostgreSQL не даёт менять тип столбца, на который
смотрит представление. Если новая версия Django поменяет auth_user, её
миграция упала бы. Поэтому перед каждым migrate представление убираем,
а после — создаём заново (сигналы подключены в main/apps.py).
"""

from django.db import connections

REQUIRED_TABLES = {"auth_user", "auth_user_groups", "auth_group", "main_profile"}

CREATE = """
CREATE OR REPLACE VIEW site_users AS
SELECT u.id,
       u.username,
       u.email,
       u.first_name,
       u.last_name,
       coalesce(p.phone, '') AS phone,
       u.is_active,
       u.is_staff,
       u.is_superuser,
       coalesce(string_agg(g.name, ', ' ORDER BY g.name), '') AS groups,
       u.date_joined,
       u.last_login
  FROM auth_user u
  LEFT JOIN main_profile p ON p.user_id = u.id
  LEFT JOIN auth_user_groups ug ON ug.user_id = u.id
  LEFT JOIN auth_group g ON g.id = ug.group_id
 GROUP BY u.id, p.phone
"""

COMMENT = (
    "Пользователи сайта и админки, без паролей. Только для чтения: "
    "меняйте пользователей в админке сайта. Пересоздаётся после каждого migrate."
)


def drop_view(sender, using="default", **kwargs):
    connection = connections[using]
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("DROP VIEW IF EXISTS site_users")


def create_view(sender, using="default", **kwargs):
    connection = connections[using]
    if connection.vendor != "postgresql":
        return
    # Например, после migrate auth zero таблиц пользователей нет — и смотреть не на что
    if not REQUIRED_TABLES <= set(connection.introspection.table_names()):
        return
    with connection.cursor() as cursor:
        cursor.execute(CREATE)
        cursor.execute("COMMENT ON VIEW site_users IS %s", [COMMENT])
