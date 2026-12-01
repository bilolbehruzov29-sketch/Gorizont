"""Demo data for the SCHOOL environment and the LEARNING Digital Library (idempotent).

Textbooks and books created here are Горизонт's own short demo documents, clearly labelled as
demo material — they are NOT real school textbooks and do not claim to belong to any real school.
"""
import random
from datetime import time, timedelta
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.core.pdfgen import build_pdf
from apps.library.models import BookCategory, DigitalBook
from apps.school import models as m

DEMO_SOURCE = "Демо-материал «Горизонт» (не реальный учебник)"
SUBJECTS = [("Алгебра", "algebra", "bi-calculator", "#38bdf8"), ("Геометрия", "geometry", "bi-triangle", "#60a5fa"),
            ("Физика", "physics", "bi-lightning-charge", "#a78bfa"), ("Биология", "biology", "bi-flower1", "#34d399"),
            ("Русский язык", "russian", "bi-chat-quote", "#fbbf24"), ("Английский язык", "english", "bi-translate", "#f472b6"),
            ("История таджикского народа", "history-tj", "bi-bank", "#fb923c"), ("Информатика", "informatics", "bi-cpu", "#22d3ee")]
TIMES = [(time(8, 0), time(8, 45)), (time(8, 55), time(9, 40)), (time(9, 55), time(10, 40)), (time(10, 50), time(11, 35)),
         (time(11, 45), time(12, 30)), (time(12, 40), time(13, 25))]
BOOK_CATEGORIES = [("Программирование", "programming", "bi-code-slash"), ("Наука", "science", "bi-lightbulb"), ("Математика", "mathematics", "bi-calculator"),
                   ("Языки", "languages", "bi-translate"), ("Бизнес", "business", "bi-briefcase"), ("Технологии", "technology", "bi-cpu"),
                   ("Дизайн", "design", "bi-palette"), ("Личностное развитие", "personal-development", "bi-person-up")]
BOOKS = [
    ("programming", "Python: первые шаги", "Команда «Горизонт»", "Короткое введение в Python: переменные, условия, циклы и функции с примерами.",
     [("Глава 1. Переменные и типы", ["Переменная — это имя, которое ссылается на значение. В Python тип определяется автоматически: число 5 — int, 3.14 — float, 'привет' — str.",
                                      "Пример: name = 'Самир'; age = 15; print(f'{name}: {age}'). Функция print выводит значение на экран."]),
      ("Глава 2. Условия", ["Оператор if позволяет выполнять код только при выполнении условия. Ветка elif проверяет следующее условие, else выполняется, если ни одно не подошло.",
                            "Сравнения: ==, !=, <, >, <=, >=. Логические операторы: and, or, not."]),
      ("Глава 3. Циклы", ["Цикл for перебирает элементы последовательности: for i in range(5): print(i). Цикл while повторяет блок, пока условие истинно.",
                          "Команда break прерывает цикл, continue — переходит к следующей итерации."]),
      ("Глава 4. Функции", ["Функция объявляется словом def. Она принимает аргументы и возвращает результат через return.",
                            "Хорошая функция делает одну вещь и имеет понятное имя: def area(width, height): return width * height."])]),
    ("science", "Фотосинтез простыми словами", "Команда «Горизонт»", "Как растения превращают свет, воду и углекислый газ в сахар и кислород.",
     [("Глава 1. Что такое фотосинтез", ["Фотосинтез — процесс образования органических веществ из углекислого газа и воды на свету. Он происходит в хлоропластах.",
                                         "Суммарное уравнение: 6CO₂ + 6H₂O → C₆H₁₂O₆ + 6O₂."]),
      ("Глава 2. Световая фаза", ["В тилакоидах энергия света расщепляет воду. Выделяется кислород, образуются АТФ и НАДФ·Н."]),
      ("Глава 3. Темновая фаза", ["В строме хлоропласта в цикле Кальвина углекислый газ фиксируется, и синтезируется глюкоза с использованием АТФ и НАДФ·Н."])]),
    ("mathematics", "Уравнения без страха", "Команда «Горизонт»", "Линейные и квадратные уравнения с разобранными примерами.",
     [("Глава 1. Линейные уравнения", ["Уравнение ax + b = 0 при a ≠ 0 имеет единственный корень x = −b/a.", "Пример: 3x − 6 = 0 → x = 2."]),
      ("Глава 2. Квадратные уравнения", ["ax² + bx + c = 0. Дискриминант D = b² − 4ac. При D > 0 — два корня, при D = 0 — один, при D < 0 — нет действительных корней."]),
      ("Глава 3. Теорема Виета", ["Для x² + px + q = 0 сумма корней равна −p, произведение равно q."])]),
    ("languages", "English Starter: Everyday Phrases", "Горизонт Team", "Basic English phrases for school and everyday life.",
     [("Chapter 1. Greetings", ["Hello! Good morning! How are you? — I'm fine, thank you.", "Nice to meet you. See you tomorrow."]),
      ("Chapter 2. At school", ["May I come in? Could you repeat, please? What is the homework for tomorrow?"])]),
    ("design", "Основы визуального дизайна", "Команда «Горизонт»", "Композиция, контраст, цвет и типографика для начинающих.",
     [("Глава 1. Композиция", ["Выравнивание, близость и повтор помогают читателю понять структуру страницы."]),
      ("Глава 2. Цвет и контраст", ["Контраст текста к фону должен быть не ниже 4.5:1 для обычного текста."])]),
    ("personal-development", "Как учиться эффективно", "Команда «Горизонт»", "Интервальное повторение, активное вспоминание и планирование.",
     [("Глава 1. Активное вспоминание", ["Закройте конспект и попробуйте пересказать тему своими словами — это эффективнее перечитывания."]),
      ("Глава 2. Интервальное повторение", ["Повторяйте материал через 1, 3, 7 и 14 дней — так знания переходят в долговременную память."])]),
]


class Command(BaseCommand):
    help = "Create demo SCHOOL data and Digital Library books."

    @transaction.atomic
    def handle(self, *args, **opts):
        random.seed(42)
        self._library()
        if m.School.objects.exists():
            self.stdout.write(self.style.WARNING("School demo data already present."))
            return
        today = timezone.localdate()
        cur = m.Curriculum.objects.create(name="Демо-программа: русский язык обучения, 5–11 кл.", language="ru", grade_from=5, grade_to=11,
                                          is_official=False, description="Демонстрационная программа «Горизонт» для проверки подбора учебников.")
        school = m.School.objects.create(name="Демо-школа №1 «Горизонт»", short_name="Демо-школа №1", city="Душанбе", language="ru")
        subjects = {code: m.SchoolSubject.objects.create(school=school, name=name, code=code, icon=icon, color=color,
                                                         description=f"Школьный предмет «{name}».") for name, code, icon, color in SUBJECTS}
        teacher_user = User.objects.filter(username="nodira").first() or User.objects.create_user(
            username="nodira", email="nodira@eduverse.local", password="School12345!", first_name="Нодира", last_name="Рахимова", role="school_teacher")
        names = [("Рахимова Нодира", ["algebra", "geometry"], teacher_user), ("Каримов Бахтиёр", ["physics", "informatics"], None),
                 ("Сафарова Зухра", ["biology"], None), ("Иванова Ольга", ["russian"], None), ("Назаров Фарход", ["english", "history-tj"], None)]
        teachers = {}
        for full, codes, user in names:
            t = m.SchoolTeacher.objects.create(school=school, full_name=full, user=user)
            t.subjects.set([subjects[c] for c in codes])
            for c in codes:
                teachers[c] = t
        cls = m.SchoolClass.objects.create(school=school, grade=9, letter="А", language="ru", curriculum=cur, homeroom_teacher=teachers["algebra"])
        cls_b = m.SchoolClass.objects.create(school=school, grade=10, letter="Б", language="ru", curriculum=cur, homeroom_teacher=teachers["physics"])
        for code, subj in subjects.items():
            m.ClassSubject.objects.create(school_class=cls, subject=subj, teacher=teachers[code], hours_per_week=3 if code in ("algebra", "russian") else 2)
            m.ClassSubject.objects.create(school_class=cls_b, subject=subj, teacher=teachers[code])
        order = ["algebra", "russian", "physics", "english", "biology", "geometry", "history-tj", "informatics", "algebra", "russian", "english", "physics"]
        for wd in range(6):
            for n in range(1, 6 if wd < 5 else 4):
                code = order[(wd * 3 + n) % len(order)]
                m.TimetableEntry.objects.create(school_class=cls, subject=subjects[code], teacher=teachers[code], weekday=wd, lesson_number=n,
                                                start_time=TIMES[n - 1][0], end_time=TIMES[n - 1][1], room=str(200 + n * 3), source=m.Source.SCHOOL)
        entry = m.TimetableEntry.objects.filter(school_class=cls, weekday=(today.weekday() + 1) % 6).first()
        if entry:
            m.TimetableChange.objects.create(entry=entry, date=today + timedelta(days=1 if today.weekday() < 5 else 2), kind="replaced",
                                             new_subject=subjects["informatics"], new_teacher=teachers["informatics"], note="Замена: учитель на семинаре")
        students = list(User.objects.filter(role="student").order_by("id")[:8])
        for i, st in enumerate(students):
            m.SchoolStudentProfile.objects.update_or_create(user=st, defaults={"school": school, "school_class": cls if i < 6 else cls_b,
                                                                               "confirmed_by_student": True, "confirmed_by_school": i < 6, "source": m.Source.SCHOOL})
        for st in students[:6]:
            for d in range(1, 40, 2):
                day = today - timedelta(days=d)
                if day.weekday() == 6:
                    continue
                code = order[d % len(order)]
                m.SchoolGrade.objects.create(student=st, subject=subjects[code], teacher=teachers[code], value=Decimal(random.choice([3, 4, 4, 5, 5, 5])),
                                             date=day, kind="test" if d % 9 == 0 else "lesson", source=m.Source.SCHOOL)
                status = random.choices(["present", "absent", "late", "excused"], [88, 4, 5, 3])[0]
                m.SchoolAttendance.objects.create(student=st, date=day, subject=subjects[code], lesson_number=1 + d % 5, status=status,
                                                  minutes_late=7 if status == "late" else 0, source=m.Source.SCHOOL)
        hw = [("algebra", "Квадратные уравнения: № 312–318", "Решите уравнения через дискриминант. Для № 318 используйте теорему Виета.", 1),
              ("physics", "Задачи на второй закон Ньютона", "Решите задачи 4–8 из параграфа 12, оформите «Дано — Решение — Ответ».", 2),
              ("russian", "Сочинение «Мой любимый писатель»", "Объём 1,5–2 страницы. Используйте сложноподчинённые предложения.", 4),
              ("biology", "Конспект: фотосинтез", "Составьте конспект параграфа 18 и схему световой и темновой фаз.", 3),
              ("english", "Present Perfect: exercises 5–7", "Workbook p. 42. Write 5 sentences about your experience.", -2),
              ("geometry", "Классная работа: подобие треугольников", "Решите № 540–544 на уроке и сдайте фото решения.", 0),
              ("algebra", "Классная работа: самостоятельная по теореме Виета", "Вариант 1 — нечётные номера, вариант 2 — чётные.", 0)]
        for code, title, desc, due in hw:
            if code not in subjects:
                continue
            m.SchoolHomework.objects.create(school_class=cls, subject=subjects[code], teacher=teachers.get(code), title=title, description=desc,
                                            kind="classwork" if title.startswith("Классная") else "homework",
                                            issue_date=today if due == 0 else today - timedelta(days=2), due_date=today + timedelta(days=due),
                                            source=m.Source.SCHOOL)
        m.SchoolExam.objects.create(school_class=cls, subject=subjects["algebra"], title="Контрольная работа №3: квадратные уравнения", date=today + timedelta(days=6),
                                    start_time=time(8, 55), room="215", source=m.Source.SCHOOL)
        m.SchoolExam.objects.create(school_class=cls, subject=subjects["physics"], title="Тест по динамике", date=today + timedelta(days=10), source=m.Source.SCHOOL)
        m.SchoolAnnouncement.objects.create(school=school, title="Родительское собрание", body="В пятницу в 17:00 в актовом зале. Тема: итоги второй четверти.", author=teacher_user)
        m.SchoolAnnouncement.objects.create(school=school, school_class=cls, title="Экскурсия 9А", body="В субботу экскурсия в Национальный музей. Сбор в 9:00 у школы.", author=teacher_user)
        for code, name in (("algebra", "Алгебра"), ("physics", "Физика"), ("biology", "Биология"), ("english", "Английский язык")):
            pdf = build_pdf(f"Демо-учебник: {name}, 9 класс", "Демонстрационный материал «Горизонт». Не является реальным школьным учебником.",
                            [(f"Глава {i}. {name}: раздел {i}", [f"Демонстрационный текст для проверки школьной библиотеки «Горизонт». Раздел {i} предмета «{name}»."] * 4) for i in range(1, 5)],
                            footer="Горизонт demo")
            tb = m.SchoolTextbook.objects.create(title=f"Демо-учебник: {name}, 9 класс", subject_code=code, subject_name=name, grade=9, language="ru", curriculum=cur,
                                                 authors="Команда «Горизонт»", publisher="Горизонт", year=today.year, academic_year=cls.academic_year,
                                                 source_name=DEMO_SOURCE, license="Собственный демо-материал «Горизонт»", verification="verified",
                                                 pdf=ContentFile(pdf, name="demo.pdf"), notes="Создан командой seed_school для демонстрации подбора учебников.")
            if code == "algebra":
                m.ClassTextbook.objects.create(school_class=cls, subject=subjects[code], textbook=tb, evidence="Демо: подтверждено администратором «Горизонт»")
        m.SchoolTextbook.objects.create(title="Учебник, ожидающий проверки (демо)", subject_code="geometry", subject_name="Геометрия", grade=9, language="ru",
                                        source_name="Не указан", verification="unverified")
        self.stdout.write(self.style.SUCCESS("School demo ready. School teacher: nodira / School12345!"))

    def _library(self):
        if DigitalBook.objects.exists():
            return
        cats = {slug: BookCategory.objects.get_or_create(slug=slug, defaults={"name": name, "icon": icon, "order": i})[0]
                for i, (name, slug, icon) in enumerate(BOOK_CATEGORIES)}
        admin = User.objects.filter(is_superuser=True).first()
        for slug, title, author, desc, chapters in BOOKS:
            pdf = build_pdf(title, desc, chapters, footer="Горизонт · CC BY 4.0")
            from pypdf import PdfReader
            import io

            DigitalBook.objects.create(title=title, author=author, description=desc, category=cats[slug], language="en" if "English" in title else "ru",
                                       pages=len(PdfReader(io.BytesIO(pdf)).pages), pdf=ContentFile(pdf, name="book.pdf"), license="own",
                                       publisher="Горизонт", year=timezone.localdate().year, uploaded_by=admin)
