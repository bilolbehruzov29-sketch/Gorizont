from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse

from apps.core.pdfgen import build_pdf
from apps.core.testing import make_user
from apps.library.models import BookCategory, DigitalBook


class DigitalLibraryTests(TestCase):
    def setUp(self):
        self.cat = BookCategory.objects.create(name="Programming", slug="programming")
        pdf = build_pdf("Book", "Sub", [("Chapter 1", ["Text about python loops"]), ("Chapter 2", ["More"])])
        self.book = DigitalBook.objects.create(title="Python", author="A", category=self.cat, pdf=ContentFile(pdf, name="b.pdf"), license="own")
        self.hidden = DigitalBook.objects.create(title="Hidden", author="A", category=self.cat, pdf=ContentFile(pdf, name="h.pdf"), license="own", is_published=False)
        self.s = make_user("reader1")

    def test_catalog_and_detail(self):
        self.client.force_login(self.s)
        r = self.client.get(reverse("library:books") + "?category=programming")
        self.assertContains(r, "Python")
        self.assertNotContains(r, "Hidden")
        self.assertEqual(self.client.get(self.book.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(reverse("reader:read", args=["book", self.hidden.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("reader:file", args=["book", self.book.pk]))["Content-Type"], "application/pdf")

    def test_only_staff_manage_books(self):
        self.client.force_login(self.s)
        self.assertEqual(self.client.get(reverse("library:book_create")).status_code, 403)

    def test_pdf_outline_generated(self):
        from pypdf import PdfReader

        with self.book.pdf.open("rb") as fh:
            self.assertEqual([o.title for o in PdfReader(fh).outline], ["Chapter 1", "Chapter 2"])
