"""Shared PDF reader for LEARNING books and SCHOOL textbooks (separate documents, same tooling)."""
import json

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from apps.library.models import DigitalBook
from apps.school.models import SchoolTextbook

from .models import Bookmark, Favorite, Note, ReadingProgress


def resolve(user, kind, pk):
    """Return (document, field_name) if the user may read it."""
    if kind == "book":
        doc = get_object_or_404(DigitalBook, pk=pk)
        if not doc.is_published and not user.is_platform_admin:
            raise Http404
        return doc, "book"
    if kind == "textbook":
        doc = get_object_or_404(SchoolTextbook, pk=pk)
        if doc.verification != SchoolTextbook.Verification.VERIFIED and not user.is_platform_admin:
            raise Http404  # unverified/rejected textbooks are never shown to students
        return doc, "textbook"
    raise Http404


@login_required
def read(request, kind, pk):
    doc, field = resolve(request.user, kind, pk)
    pdf = doc.pdf
    if not pdf:
        raise Http404
    back = doc.get_absolute_url()
    return render(request, "reader/reader.html", {"doc": doc, "kind": kind, "back": back,
                                                  "title": doc.title, "env": "school" if kind == "textbook" else "learning"})


@login_required
def pdf_file(request, kind, pk):
    doc, _f = resolve(request.user, kind, pk)
    if not doc.pdf:
        raise Http404
    resp = FileResponse(doc.pdf.open("rb"), content_type="application/pdf")
    resp["Content-Disposition"] = "inline"
    resp["Cache-Control"] = "private, max-age=3600"
    return resp


def _ref(field, doc):
    return {field: doc}


@login_required
def state(request, kind, pk):
    doc, field = resolve(request.user, kind, pk)
    ref = _ref(field, doc)
    p = ReadingProgress.objects.filter(user=request.user, **ref).first()
    return JsonResponse({
        "progress": {"page": p.last_page, "total": p.total_pages} if p else None,
        "bookmarks": [{"id": b.pk, "page": b.page, "label": b.label} for b in Bookmark.objects.filter(user=request.user, **ref)],
        "notes": [{"id": n.pk, "page": n.page, "text": n.text, "quote": n.quote} for n in Note.objects.filter(user=request.user, **ref)],
        "favorite": Favorite.objects.filter(user=request.user, **ref).exists(),
    })


@login_required
@require_POST
def action(request, kind, pk, what):
    doc, field = resolve(request.user, kind, pk)
    ref = _ref(field, doc)
    try:
        data = json.loads(request.body or "{}")
    except ValueError:
        return JsonResponse({"error": "bad json"}, status=400)
    user = request.user
    if what == "progress":
        page, total = max(1, int(data.get("page", 1))), max(0, int(data.get("total", 0)))
        ReadingProgress.objects.update_or_create(user=user, **ref, defaults={"last_page": min(page, total or page), "total_pages": total})
        return JsonResponse({"ok": True})
    if what == "bookmark":
        b = Bookmark.objects.create(user=user, page=max(1, int(data.get("page", 1))), label=str(data.get("label", ""))[:120], **ref)
        return JsonResponse({"id": b.pk, "page": b.page, "label": b.label})
    if what == "note":
        text = str(data.get("text", "")).strip()[:5000]
        if not text:
            return JsonResponse({"error": "empty"}, status=400)
        n = Note.objects.create(user=user, page=max(1, int(data.get("page", 1))), text=text, quote=str(data.get("quote", ""))[:500], **ref)
        return JsonResponse({"id": n.pk, "page": n.page, "text": n.text, "quote": n.quote})
    if what == "favorite":
        fav = Favorite.objects.filter(user=user, **ref).first()
        if fav:
            fav.delete()
            return JsonResponse({"favorite": False})
        Favorite.objects.create(user=user, **ref)
        return JsonResponse({"favorite": True})
    if what in ("delete-bookmark", "delete-note"):
        model = Bookmark if what == "delete-bookmark" else Note
        deleted, _ = model.objects.filter(user=user, pk=data.get("id"), **ref).delete()  # only the owner's rows
        return JsonResponse({"deleted": bool(deleted)})
    raise Http404
