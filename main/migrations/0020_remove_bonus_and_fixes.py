# -*- coding: utf-8 -*-
"""
Балльная система убрана целиком; заодно — подсказки у коллекции и два текста.

- Таблица движений баллов, поля «списано/начислено баллов» у заказа, отметка
  «баллы пересчитаны» у возврата и три настройки баллов удаляются.
- У группы «Менеджер каталога» снимаются права на баллы, сами права и запись
  о модели в списке типов удаляются: иначе они остались бы в базе «висеть» и
  показывались бы в списке прав пользователя.
- Исходные тексты «Доставки» обещали оплату, которой на сайте нет (карта на
  сайте, СБП, «Подели», «Сплит», «Долями»), и доставку с примеркой. Там, где
  заказчик текст не менял, он заменяется на действующий.

Проверено перед удалением: в рабочей базе баллов не было ни одной записи.
На любой другой базе миграция проверяет это сама (проверить_что_баллов_нет) и
останавливается, если баллами успели воспользоваться: суммы таких заказов
посчитаны со скидкой, и удалять её основание молча нельзя.
"""

import django.core.validators
from django.db import migrations, models

ГРУППА = "Менеджер каталога"
ПРАВА_БАЛЛОВ = ("view_bonusentry", "add_bonusentry")

ТЕКСТЫ = {
    "delivery_pay_list": (
        "Картой на сайте или в приложении\nСБП\nПодели\nЯндекс Сплит\nДолями",
        "При получении — наличными или картой\nПо счёту — для организаций",
    ),
    "delivery_intro": (
        "Доставку с примеркой оформляем, если в заказе не больше 5 позиций. Чулочно-носочные "
        "изделия, аксессуары, бельё и косметику примерить не получится.\n\n"
        "Если отказываетесь от покупки, стоимость доставки удерживаем.",
        "Способы, цены и сроки доставки — ниже.\n\n"
        "Если отказываетесь от покупки, стоимость доставки удерживаем.",
    ),
}


def проверить_что_баллов_нет(apps, schema_editor):
    BonusEntry = apps.get_model("main", "BonusEntry")
    Order = apps.get_model("main", "Order")
    записей = BonusEntry.objects.count()
    заказов = Order.objects.exclude(bonus_spent=0).count()
    if записей or заказов:
        raise RuntimeError(
            "Миграция 0020 удаляет балльную систему, а в этой базе ею пользовались: "
            "движений баллов — %d, заказов с оплатой баллами — %d. Сначала решите, что "
            "делать с остатками покупателей и суммами этих заказов." % (записей, заказов))


def убрать_права(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    LogEntry = apps.get_model("admin", "LogEntry")
    for тип in ContentType.objects.filter(app_label="main", model="bonusentry"):
        # Журнал действий админки ссылается на тип записи: строки оставляем,
        # ссылку обнуляем — иначе база не дала бы удалить сам тип
        LogEntry.objects.filter(content_type=тип).update(content_type=None)
        # Вместе с правами уходят и их выдачи группам и пользователям
        Permission.objects.filter(content_type=тип).delete()
        тип.delete()


def вернуть_права(apps, schema_editor):
    # Откат: модель уже создана заново, заводим её права и возвращаем группе
    from django.contrib.auth.management import create_permissions

    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None
    group = apps.get_model("auth", "Group").objects.filter(name=ГРУППА).first()
    if group:
        group.permissions.add(*apps.get_model("auth", "Permission").objects.filter(
            content_type__app_label="main", codename__in=ПРАВА_БАЛЛОВ))


def _заменить(apps, откуда, куда):
    SiteText = apps.get_model("main", "SiteText")
    for key, пара in ТЕКСТЫ.items():
        # Только нетронутый текст: то, что заказчик уже переписал, не трогаем
        SiteText.objects.filter(key=key, text=пара[откуда]).update(text=пара[куда])


def обновить_тексты(apps, schema_editor):
    _заменить(apps, 0, 1)


def вернуть_тексты(apps, schema_editor):
    _заменить(apps, 1, 0)


class Migration(migrations.Migration):

    dependencies = [
        ('main', '0019_office_and_site_texts'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('admin', '0003_logentry_add_action_flag_choices'),
    ]

    operations = [
        migrations.RunPython(проверить_что_баллов_нет, migrations.RunPython.noop),
        migrations.RunPython(убрать_права, вернуть_права),
        migrations.RunPython(обновить_тексты, вернуть_тексты),
        migrations.RemoveIndex(
            model_name='bonusentry',
            name='main_bonuse_user_id_850112_idx',
        ),
        migrations.RemoveField(
            model_name='order',
            name='bonus_earned',
        ),
        migrations.RemoveField(
            model_name='order',
            name='bonus_spent',
        ),
        migrations.RemoveField(
            model_name='returnrequest',
            name='bonus_settled',
        ),
        migrations.RemoveField(
            model_name='shopsettings',
            name='bonus_delay_days',
        ),
        migrations.RemoveField(
            model_name='shopsettings',
            name='bonus_max_share',
        ),
        migrations.RemoveField(
            model_name='shopsettings',
            name='bonus_percent',
        ),
        migrations.AlterField(
            model_name='collection',
            name='banner',
            field=models.CharField(blank=True, choices=[('', 'Как у каталога — интерьер'), ('banners/banner-interior', 'Интерьер'), ('banners/banner-field', 'Поле'), ('banners/banner-forest', 'Лес'), ('banners/banner-palms', 'Пальмы'), ('banners/banner-wheat', 'Пшеница'), ('banners/banner-women', 'Женское: Москва вечером'), ('banners/banner-men', 'Мужское: Москва вечером'), ('banners/banner-new', 'Новинки: Москва вечером')], help_text='Картинка наверху страницы коллекции. У «Новинок», «Женского» и «Мужского» поверх своей картинки идёт ролик; выберете другую — ролика не будет, останется картинка.', max_length=120, validators=[django.core.validators.RegexValidator('^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)*$', 'Путь из латинских букв, цифр, «-», «_» и «/» — например banners/banner-field')], verbose_name='баннер'),
        ),
        migrations.AlterField(
            model_name='collection',
            name='name',
            field=models.CharField(db_collation='russian', help_text='Так коллекция называется в меню и в подвале сайта.', max_length=80, verbose_name='название'),
        ),
        migrations.AlterField(
            model_name='collection',
            name='position',
            field=models.PositiveSmallIntegerField(default=0, help_text='Чем меньше число, тем выше коллекция в меню.', verbose_name='порядок'),
        ),
        migrations.AlterField(
            model_name='collection',
            name='show_in_menu',
            field=models.BooleanField(default=True, help_text='Снимите — коллекция пропадёт из меню и подвала, но откроется по ссылке.', verbose_name='показывать в меню'),
        ),
        migrations.AlterField(
            model_name='collection',
            name='slug',
            field=models.SlugField(blank=True, help_text='Адрес страницы коллекции. Заполнится сам из названия; после создания не меняется.', max_length=40, unique=True, verbose_name='код'),
        ),
        migrations.AlterField(
            model_name='collection',
            name='title',
            field=models.CharField(blank=True, db_collation='russian', help_text='Крупная надпись на странице коллекции. Пусто — название.', max_length=120, verbose_name='заголовок страницы'),
        ),
        migrations.DeleteModel(
            name='BonusEntry',
        ),
        # Срок возврата — не меньше семи дней по закону (в базе ничего не меняет)
        migrations.AlterField(
            model_name='shopsettings',
            name='return_days',
            field=models.PositiveSmallIntegerField(default=14, help_text='Сколько дней после получения заказа вещь можно вернуть, не меньше 7. Отсчёт — с того дня, когда заказ отмечен выполненным. Срок сам подставляется на главную, в «Доставку» и в оферту.', validators=[django.core.validators.MinValueValidator(7, 'Не меньше 7 дней: это срок по закону о продаже через интернет')], verbose_name='срок возврата, дней'),
        ),
    ]
