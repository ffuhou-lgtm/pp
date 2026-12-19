# -*- coding: utf-8 -*-
"""
Почта демо-копии: письмо печатается в окно сервера и сохраняется файлом.

В демо нет почтового сервера, а без кода из письма не завершить
регистрацию и не сменить почту. Поэтому в режиме DEBUG письма не теряются:
каждое выводится в консоль (как раньше) и дополнительно кладётся в папку
logs/mail отдельным файлом .eml — его можно открыть любым текстовым
редактором и прочитать код подтверждения.
"""

import os
import threading
import time
import uuid

from django.conf import settings
from django.core.mail.backends.console import EmailBackend as ConsoleEmailBackend


class EmailBackend(ConsoleEmailBackend):
    def __init__(self, fail_silently=False, file_path=None, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.file_path = file_path or os.path.join(settings.BASE_DIR, "logs", "mail")
        os.makedirs(self.file_path, exist_ok=True)
        self._file_lock = threading.Lock()

    def write_message(self, message):
        # Сначала в консоль, как штатная почта DEBUG-режима
        super().write_message(message)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        name = "%s-%s.eml" % (stamp, uuid.uuid4().hex[:8])
        target = os.path.join(self.file_path, name)
        with self._file_lock:
            with open(target, "wb") as handle:
                handle.write(message.message().as_bytes())
