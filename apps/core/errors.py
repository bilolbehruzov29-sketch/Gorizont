from django.shortcuts import render
from django.utils.translation import gettext as _


def forbidden(request, exception=None):
    return render(request, "errors/error.html", {"code": 403, "title": _("Доступ запрещён"),
                                                 "text": _("У вашей роли нет прав на эту страницу или объект.")}, status=403)


def not_found(request, exception=None):
    return render(request, "errors/error.html", {"code": 404, "title": _("Страница не найдена"),
                                                 "text": _("Возможно, она была удалена или у вас нет к ней доступа.")}, status=404)


def server_error(request):
    return render(request, "errors/error.html", {"code": 500, "title": _("Ошибка сервера"),
                                                 "text": _("Мы уже разбираемся. Попробуйте позже.")}, status=500)
