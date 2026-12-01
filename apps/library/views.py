from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.permissions import teacher_or_admin_required
from apps.courses.models import CourseCategory

from .forms import LibraryItemForm
from .models import LibraryItem, visible_library_items


@login_required
def item_list(request):
    qs = visible_library_items(request.user)
    q, cat, ext = request.GET.get("q", "").strip(), request.GET.get("category"), request.GET.get("type")
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(description__icontains=q))
    if cat:
        qs = qs.filter(category__slug=cat)
    if ext:
        qs = qs.filter(file__iendswith="." + ext)
    page = Paginator(qs, 24).get_page(request.GET.get("page"))
    return render(request, "library/list.html", {"page": page, "categories": CourseCategory.objects.all(), "q": q, "cat": cat, "ext": ext})


@teacher_or_admin_required
def item_upload(request):
    form = LibraryItemForm(request.POST or None, request.FILES or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.uploaded_by = request.user
        item.save()
        messages.success(request, _("Материал добавлен в библиотеку."))
        return redirect("library:list")
    return render(request, "library/upload.html", {"form": form})


@login_required
def item_download(request, pk):
    item = get_object_or_404(LibraryItem, pk=pk)
    if not item.can_view(request.user):
        raise PermissionDenied
    LibraryItem.objects.filter(pk=pk).update(downloads=F("downloads") + 1)
    inline = request.GET.get("view") == "1" and item.extension == "pdf"
    return FileResponse(item.file.open("rb"), as_attachment=not inline, filename=item.file.name.rsplit("/", 1)[-1])


@login_required
@require_POST
def item_delete(request, pk):
    item = get_object_or_404(LibraryItem, pk=pk)
    if not (request.user.is_platform_admin or item.uploaded_by_id == request.user.id):
        raise PermissionDenied
    item.file.delete(save=False)
    item.delete()
    messages.success(request, _("Удалено."))
    return redirect("library:list")


# ---------------- LEARNING Digital Library ----------------
from apps.core.permissions import has_role  # noqa: E402

from .forms import DigitalBookForm  # noqa: E402
from .models import BookCategory, DigitalBook  # noqa: E402


@login_required
def books(request):
    from apps.reader.models import Favorite, ReadingProgress

    qs = DigitalBook.objects.filter(is_published=True).select_related("category")
    q, cat, lang, only_fav = request.GET.get("q", "").strip(), request.GET.get("category"), request.GET.get("lang"), request.GET.get("fav")
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(author__icontains=q) | Q(description__icontains=q))
    if cat:
        qs = qs.filter(category__slug=cat)
    if lang:
        qs = qs.filter(language=lang)
    favs = set(Favorite.objects.filter(user=request.user, book__isnull=False).values_list("book_id", flat=True))
    if only_fav:
        qs = qs.filter(pk__in=favs)
    progress = {p.book_id: p for p in ReadingProgress.objects.filter(user=request.user, book__isnull=False).select_related("book")}
    reading = sorted([p for p in progress.values() if p.book.is_published], key=lambda p: p.updated_at, reverse=True)[:4]
    return render(request, "library/books.html", {"page": Paginator(qs, 24).get_page(request.GET.get("page")), "categories": BookCategory.objects.annotate(n=Count("books")),
                                                  "q": q, "cat": cat, "lang": lang, "fav": only_fav, "favs": favs, "progress": progress, "reading": reading,
                                                  "can_manage": has_role(request.user, "teacher", "admin")})


@login_required
def book_detail(request, pk):
    from apps.reader.models import Bookmark, Favorite, Note, ReadingProgress

    book = get_object_or_404(DigitalBook.objects.select_related("category"), pk=pk)
    if not book.is_published and not request.user.is_platform_admin:
        raise PermissionDenied
    return render(request, "library/book.html", {
        "book": book, "progress": ReadingProgress.objects.filter(user=request.user, book=book).first(),
        "is_fav": Favorite.objects.filter(user=request.user, book=book).exists(),
        "notes": Note.objects.filter(user=request.user, book=book)[:20], "bookmarks": Bookmark.objects.filter(user=request.user, book=book),
        "similar": DigitalBook.objects.filter(category=book.category, is_published=True).exclude(pk=book.pk)[:4],
        "can_manage": request.user.is_platform_admin or book.uploaded_by_id == request.user.id})


@teacher_or_admin_required
def manage_books(request):
    qs = DigitalBook.objects.select_related("category")
    if not request.user.is_platform_admin:
        qs = qs.filter(uploaded_by=request.user)
    return render(request, "library/manage_books.html", {"items": qs})


@teacher_or_admin_required
def book_form(request, pk=None):
    book = get_object_or_404(DigitalBook, pk=pk) if pk else None
    if book and not (request.user.is_platform_admin or book.uploaded_by_id == request.user.id):
        raise PermissionDenied
    form = DigitalBookForm(request.POST or None, request.FILES or None, instance=book)
    if request.method == "POST" and form.is_valid():
        b = form.save(commit=False)
        if not book:
            b.uploaded_by = request.user
        if not b.pages and b.pdf:
            try:
                from pypdf import PdfReader

                b.pdf.seek(0)
                b.pages = len(PdfReader(b.pdf).pages)
                b.pdf.seek(0)
            except Exception:  # noqa: BLE001
                pass
        b.save()
        from apps.accounts.audit import log_action

        log_action(request.user, "library.book.save", f"Book saved: {b}", b, request)
        messages.success(request, _("Книга сохранена."))
        return redirect(b)
    return render(request, "library/book_form.html", {"form": form, "book": book})


@teacher_or_admin_required
@require_POST
def book_delete(request, pk):
    book = get_object_or_404(DigitalBook, pk=pk)
    if not (request.user.is_platform_admin or book.uploaded_by_id == request.user.id):
        raise PermissionDenied
    book.pdf.delete(save=False)
    book.delete()
    messages.success(request, _("Книга удалена."))
    return redirect("library:manage_books")
