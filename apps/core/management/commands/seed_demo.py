"""Populate the database with realistic demo data for every role.

Usage: python manage.py seed_demo [--reset]
"""
from datetime import datetime, time, timedelta

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import AuditLog, User
from apps.assessments.models import Answer, Assignment, AssignmentSubmission, Exam, Question
from apps.assessments import services as asvc
from apps.core.models import PlatformSettings
from apps.courses.models import Course, CourseCategory, CourseEnrollment, LearningProgress, Lesson, StudyGroup
from apps.gamification.services import evaluate_achievements, issue_certificate
from apps.library.models import LibraryItem
from apps.live.models import LiveClass
from apps.notifications.models import Announcement, Message
from apps.schedule.models import CourseScheduleSlot

PASSWORDS = {"admin": "Admin12345!", "teacher": "Teacher12345!", "student": "Student12345!"}

TEACHERS = [
    ("aziza", "Азиза", "Каримова", "Математика и алгебра", 12),
    ("rustam", "Рустам", "Назаров", "Физика", 9),
    ("elena", "Елена", "Соколова", "Программирование (Python, Django)", 7),
    ("farrukh", "Фаррух", "Шарипов", "Биология и химия", 10),
]
STUDENTS = [("samir", "Самир", "Назаров"), ("madina", "Мадина", "Юсупова"), ("timur", "Тимур", "Рахимов"),
            ("anna", "Анна", "Петрова"), ("daler", "Далер", "Саидов"), ("nigina", "Нигина", "Алиева"),
            ("ivan", "Иван", "Смирнов"), ("zarina", "Зарина", "Холова"), ("sorbon", "Сорбон", "Мирзоев"),
            ("kamila", "Камила", "Исмоилова")]
CATEGORIES = [("Математика", "bi-calculator", "#5b5bf7"), ("Физика", "bi-lightning-charge", "#0ea5e9"),
              ("Программирование", "bi-code-slash", "#8b5cf6"), ("Биология", "bi-flower1", "#10b981"),
              ("Иностранные языки", "bi-translate", "#f59e0b"), ("История", "bi-bank", "#e11d48")]

COURSES = [
    {"title": "Алгебра: от основ до уравнений", "cat": "Математика", "teacher": "aziza", "level": "beginner", "status": "in_progress",
     "short": "Выражения, уравнения, функции и графики — понятно и с практикой.", "schedule": "Пн, Ср 16:00",
     "desc": "Курс поможет уверенно работать с алгебраическими выражениями, решать линейные и квадратные уравнения, понимать функции и строить графики. Каждый урок — теория, разобранные примеры и задания для самопроверки.",
     "lessons": [("Числовые и алгебраические выражения", "Порядок действий, подобные слагаемые, раскрытие скобок.",
                  "Алгебраическое выражение — запись из чисел, переменных и знаков действий.\n\nПорядок действий: скобки → степени → умножение и деление → сложение и вычитание.\n\nПодобные слагаемые имеют одинаковую буквенную часть: 3x и −5x. Их складывают: 3x − 5x = −2x.\n\nПример: 2(x + 3) − 4x = 2x + 6 − 4x = −2x + 6."),
                 ("Линейные уравнения", "Уравнения вида ax + b = 0 и методы их решения.",
                  "Линейное уравнение имеет вид ax + b = 0, где a ≠ 0. Решение: x = −b / a.\n\nАлгоритм: 1) раскрыть скобки; 2) перенести слагаемые с x влево, числа вправо (меняя знак); 3) привести подобные; 4) разделить на коэффициент.\n\nПример: 3(x − 2) = x + 4 → 3x − 6 = x + 4 → 2x = 10 → x = 5."),
                 ("Квадратные уравнения", "Дискриминант, формула корней, теорема Виета.",
                  "Квадратное уравнение: ax² + bx + c = 0, a ≠ 0.\n\nДискриминант D = b² − 4ac.\n• D > 0 — два корня x = (−b ± √D) / 2a;\n• D = 0 — один корень x = −b / 2a;\n• D < 0 — действительных корней нет.\n\nТеорема Виета для x² + px + q = 0: x₁ + x₂ = −p, x₁·x₂ = q.\n\nПример: x² − 5x + 6 = 0 → D = 1 → x₁ = 2, x₂ = 3."),
                 ("Функции и графики", "Линейная и квадратичная функции, чтение графиков.",
                  "Функция — правило, по которому каждому x соответствует единственное y.\n\nЛинейная функция y = kx + b — прямая; k — угловой коэффициент, b — точка пересечения с осью Oy.\n\nКвадратичная функция y = ax² + bx + c — парабола; при a > 0 ветви вверх. Вершина: x₀ = −b / 2a.")]},
    {"title": "Физика: механика Ньютона", "cat": "Физика", "teacher": "rustam", "level": "intermediate", "status": "open",
     "short": "Кинематика, законы Ньютона, импульс и энергия с опытами и задачами.", "schedule": "Вт, Чт 17:00",
     "desc": "Классическая механика — фундамент физики. Разберём движение тел, силы и законы Ньютона, закон сохранения импульса и энергии. Много задач ЕГЭ/олимпиадного уровня с пошаговыми решениями.",
     "lessons": [("Кинематика: скорость и ускорение", "Равномерное и равноускоренное движение.",
                  "Скорость v = Δs / Δt. Ускорение a = Δv / Δt.\n\nРавноускоренное движение: v = v₀ + at; s = v₀t + at²/2.\n\nПример: автомобиль разгоняется с 0 до 20 м/с за 5 с. a = 4 м/с², путь s = 4·25/2 = 50 м."),
                 ("Законы Ньютона", "Инерция, F = ma, действие и противодействие.",
                  "1-й закон: существуют инерциальные системы отсчёта, в которых тело сохраняет скорость, если на него не действуют силы (или они скомпенсированы).\n\n2-й закон: F = m·a — ускорение пропорционально равнодействующей силе и обратно пропорционально массе.\n\n3-й закон: силы взаимодействия двух тел равны по модулю и противоположны по направлению."),
                 ("Импульс и закон сохранения", "Импульс тела, замкнутые системы, реактивное движение.",
                  "Импульс p = m·v. В замкнутой системе суммарный импульс сохраняется.\n\nПример: при выстреле ружьё получает импульс, равный по модулю импульсу пули, — это отдача."),
                 ("Работа и энергия", "Кинетическая и потенциальная энергия, закон сохранения энергии.",
                  "Работа A = F·s·cos α. Кинетическая энергия Eк = mv²/2. Потенциальная энергия в поле тяжести Eп = mgh.\n\nВ отсутствие трения полная механическая энергия сохраняется: Eк + Eп = const.")]},
    {"title": "Python и Django: веб-разработка с нуля", "cat": "Программирование", "teacher": "elena", "level": "beginner", "status": "open",
     "short": "От первой программы на Python до собственного веб-приложения на Django.", "schedule": "Сб 11:00",
     "desc": "Практический курс: синтаксис Python, структуры данных, функции и ООП, затем — веб-фреймворк Django: модели, представления, шаблоны, формы и REST API. Итоговый проект — собственный сайт.",
     "lessons": [("Знакомство с Python", "Установка, переменные, типы данных, ввод/вывод.",
                  "Python — язык с простым синтаксисом.\n\nПеременные: name = 'Ali'; age = 16.\nТипы: int, float, str, bool, list, dict.\n\nprint(f'Привет, {name}!')\n\nЗадание: напишите программу, которая спрашивает имя и год рождения и выводит возраст.", "https://www.youtube.com/watch?v=rfscVS0vtbw"),
                 ("Условия и циклы", "if/elif/else, for, while, range.",
                  "for i in range(1, 11):\n    if i % 2 == 0:\n        print(i, 'чётное')\n\nwhile — повторяет, пока условие истинно. break — выход из цикла, continue — к следующей итерации."),
                 ("Функции и модули", "def, аргументы, return, импорт.",
                  "def area(w, h=1):\n    return w * h\n\nФункции делают код переиспользуемым. Модули импортируются: import math; math.sqrt(16)."),
                 ("Первое приложение на Django", "Проект, приложение, URL, view, шаблон.",
                  "django-admin startproject mysite\npython manage.py startapp blog\n\nURL → view → шаблон. Модели описывают таблицы БД, миграции создают их: python manage.py makemigrations && python manage.py migrate.")]},
    {"title": "Биология клетки и фотосинтез", "cat": "Биология", "teacher": "farrukh", "level": "beginner", "status": "open",
     "short": "Строение клетки, обмен веществ и как растения превращают свет в энергию.", "schedule": "Пт 15:00",
     "desc": "Курс о том, как устроена жизнь на клеточном уровне: органоиды, мембраны, обмен веществ, фотосинтез и дыхание. Подходит для школьников 8–11 классов.",
     "lessons": [("Строение клетки", "Органоиды растительной и животной клетки.",
                  "Клетка — элементарная единица жизни. Основные части: мембрана, цитоплазма, ядро.\n\nОрганоиды: митохондрии (энергия), рибосомы (синтез белка), ЭПС, аппарат Гольджи, лизосомы. У растений есть хлоропласты, клеточная стенка и крупная вакуоль."),
                 ("Фотосинтез", "Световая и темновая фазы, значение фотосинтеза.",
                  "Фотосинтез — образование органических веществ из CO₂ и воды на свету в хлоропластах.\n\n6CO₂ + 6H₂O → C₆H₁₂O₆ + 6O₂\n\nСветовая фаза (тилакоиды): фотолиз воды, образование АТФ и НАДФ·H, выделение O₂.\nТемновая фаза (строма, цикл Кальвина): фиксация CO₂ и синтез глюкозы."),
                 ("Клеточное дыхание", "Гликолиз, цикл Кребса, АТФ.",
                  "Дыхание — расщепление глюкозы с выделением энергии, запасаемой в АТФ.\n\nC₆H₁₂O₆ + 6O₂ → 6CO₂ + 6H₂O + энергия (до 38 АТФ).")]},
    {"title": "Английский для учёбы: Academic English", "cat": "Иностранные языки", "teacher": "aziza", "level": "intermediate", "status": "closed",
     "short": "Чтение научных текстов, лекции на английском и академическое письмо.", "schedule": "Вт 18:30",
     "desc": "Курс для тех, кто хочет учиться по англоязычным материалам: понимать лекции, читать статьи, писать эссе. Запись временно закрыта — идёт формирование группы.",
     "lessons": [("Как слушать лекции на английском", "Стратегии понимания и конспектирования.", "Слушайте ключевые слова-сигналы: firstly, however, in conclusion. Конспектируйте только идеи, а не каждое слово.")]},
    {"title": "История Центральной Азии", "cat": "История", "teacher": "farrukh", "level": "beginner", "status": "completed",
     "short": "От древних цивилизаций до Нового времени.", "schedule": "",
     "desc": "Обзорный курс по истории региона: Согдиана и Бактрия, Великий шёлковый путь, Саманиды, Тимуриды и наследие эпохи.",
     "lessons": [("Великий шёлковый путь", "Торговля и обмен идеями.", "Великий шёлковый путь соединял Китай и Средиземноморье. По нему перемещались не только товары, но и технологии, религии, языки."),
                 ("Государство Саманидов", "Расцвет науки и культуры в IX–X веках.", "При Саманидах столица Бухара стала центром науки и поэзии: Рудаки, Ибн Сина и другие.")]},
]


def minimal_pdf(title):
    text = title.encode("latin-1", "replace")
    content = b"BT /F1 24 Tf 72 720 Td (" + text + b") Tj ET"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


class Command(BaseCommand):
    help = "Create demo users, courses, lessons, classes, assignments, exams and grades."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete existing demo data first")

    @transaction.atomic
    def handle(self, *args, **opts):
        if opts["reset"]:
            Course.objects.all().delete()
            CourseCategory.objects.all().delete()
            User.objects.exclude(is_superuser=True).delete()
            LibraryItem.objects.all().delete()
            AuditLog.objects.all().delete()
            from apps.library.models import DigitalBook
            from apps.school.models import Curriculum, School, SchoolTextbook

            School.objects.all().delete()
            SchoolTextbook.objects.all().delete()
            Curriculum.objects.all().delete()
            DigitalBook.objects.all().delete()
        if Course.objects.exists():
            self.stdout.write(self.style.WARNING("Demo data already present (use --reset to recreate)."))
            return
        now = timezone.now()
        PlatformSettings.load()

        admin, _ = User.objects.get_or_create(username="admin", defaults={"email": "admin@eduverse.local", "first_name": "Главный", "last_name": "Администратор"})
        admin.role, admin.is_superuser, admin.is_staff = "admin", True, True
        admin.set_password(PASSWORDS["admin"])
        admin.save()

        cats = {name: CourseCategory.objects.create(name=name, icon=icon, color=color) for name, icon, color in CATEGORIES}
        teachers = {}
        for username, first, last, spec, exp in TEACHERS:
            t = User.objects.create_user(username=username, email=f"{username}@eduverse.local", password=PASSWORDS["teacher"],
                                         first_name=first, last_name=last, role="teacher", bio=f"Преподаватель: {spec}.")
            t.teacher_profile.specialization, t.teacher_profile.experience_years = spec, exp
            t.teacher_profile.save()
            teachers[username] = t
        students = []
        for i, (username, first, last) in enumerate(STUDENTS):
            s = User.objects.create_user(username=username, email=f"{username}@eduverse.local", password=PASSWORDS["student"],
                                         first_name=first, last_name=last, role="student")
            User.objects.filter(pk=s.pk).update(date_joined=now - timedelta(days=330 - i * 31))
            s.student_profile.grade_level = f"{9 + i % 3} класс"
            s.student_profile.learning_goals = "Подготовиться к экзаменам и поступить в университет"
            s.student_profile.save()
            students.append(s)

        courses = []
        for spec in COURSES:
            c = Course.objects.create(
                title=spec["title"], short_description=spec["short"], description=spec["desc"], category=cats[spec["cat"]],
                teacher=teachers[spec["teacher"]], level=spec["level"], status=spec["status"], schedule_text=spec["schedule"],
                max_students=25, duration_weeks=8, start_date=(now - timedelta(days=30)).date(), end_date=(now + timedelta(days=60)).date(),
                created_by=admin, enrollment_mode="platform")
            for order, lesson in enumerate(spec["lessons"], 1):
                Lesson.objects.create(course=c, title=lesson[0], summary=lesson[1], content=lesson[2], order=order,
                                      video_url=lesson[3] if len(lesson) > 3 else "", duration_minutes=45)
            g1 = StudyGroup.objects.create(course=c, name="Группа A")
            StudyGroup.objects.create(course=c, name="Группа B")
            courses.append(c)
            if spec["schedule"]:
                CourseScheduleSlot.objects.create(course=c, weekday=(len(courses) % 5), start_time=time(16 + len(courses) % 3), end_time=time(17 + len(courses) % 3, 30))
            del g1
        algebra, physics, python, biology, english, history = courses

        def enroll(course, student, group_idx=0, status="approved"):
            e = CourseEnrollment.objects.create(course=course, student=student, status=status, decided_by=admin, decided_at=now,
                                                group=course.groups.all()[group_idx] if status == "approved" else None)
            CourseEnrollment.objects.filter(pk=e.pk).update(requested_at=now - timedelta(days=60 - students.index(student) * 4))
            return e

        for i, s in enumerate(students):
            enroll(algebra, s, i % 2)
            if i < 7:
                enroll(python, s, i % 2)
            if i % 2 == 0:
                enroll(physics, s, 0)
            if i < 4:
                enroll(biology, s, 0)
            if i < 3:
                enroll(history, s, 0)
        enroll(physics, students[1], status="pending")
        enroll(biology, students[6], status="pending")

        # learning progress
        for i, s in enumerate(students):
            for lesson in list(algebra.lessons.all())[: (i % 4) + 1]:
                LearningProgress.objects.create(student=s, lesson=lesson, completed=True, completed_at=now - timedelta(days=10 - i % 5))
            for lesson in list(python.lessons.all())[: i % 3]:
                LearningProgress.objects.create(student=s, lesson=lesson, completed=True, completed_at=now - timedelta(days=5))
            s.student_profile.streak_days, s.student_profile.last_study_date = (i % 6) + 1, timezone.localdate()
            s.student_profile.save()
        for s in students[:3]:
            for lesson in history.lessons.all():
                LearningProgress.objects.get_or_create(student=s, lesson=lesson, defaults={"completed": True, "completed_at": now})

        # live classes
        def slot(days, hour):
            d = timezone.localtime(now + timedelta(days=days)).date()
            return timezone.make_aware(datetime.combine(d, time(hour)))
        LiveClass.objects.create(course=algebra, teacher=algebra.teacher, title="Разбор квадратных уравнений", scheduled_start=now + timedelta(minutes=50),
                                 description="Решаем задачи из домашнего задания и разбираем теорему Виета.", lesson=algebra.lessons.all()[2], recording_allowed=True)
        LiveClass.objects.create(course=python, teacher=python.teacher, title="Live coding: первое Django-приложение", scheduled_start=slot(1, 11),
                                 duration_minutes=90, students_can_draw=True)
        LiveClass.objects.create(course=physics, teacher=physics.teacher, title="Законы Ньютона на опытах", scheduled_start=slot(2, 17), group=physics.groups.first())
        LiveClass.objects.create(course=biology, teacher=biology.teacher, title="Фотосинтез: световая и темновая фазы", scheduled_start=slot(3, 15))
        past = LiveClass.objects.create(course=algebra, teacher=algebra.teacher, title="Линейные уравнения — практикум", scheduled_start=now - timedelta(days=3),
                                        status="ended", started_at=now - timedelta(days=3), ended_at=now - timedelta(days=3, hours=-1))
        from apps.live.models import LiveClassParticipant
        for s in students[:6]:
            LiveClassParticipant.objects.create(live_class=past, user=s, total_seconds=2700)

        # assignments + submissions
        a1 = Assignment.objects.create(course=algebra, lesson=algebra.lessons.all()[1], title="Решите 10 линейных уравнений",
                                       description="Решите уравнения из файла урока, запишите подробное решение каждого. Можно прикрепить фото.",
                                       due_date=now + timedelta(days=2), max_score=10, created_by=algebra.teacher)
        a2 = Assignment.objects.create(course=algebra, title="Квадратные уравнения: дискриминант", description="Решите 5 уравнений через дискриминант и 3 — по теореме Виета.",
                                       due_date=now - timedelta(days=1), max_score=10, created_by=algebra.teacher)
        a3 = Assignment.objects.create(course=python, title="Программа «Калькулятор возраста»", description="Напишите программу на Python, которая спрашивает имя и год рождения и выводит возраст. Пришлите файл .py.",
                                       due_date=now + timedelta(days=5), max_score=100, created_by=python.teacher)
        a4 = Assignment.objects.create(course=physics, title="Задачи на второй закон Ньютона", description="Решите задачи 1–6 из сборника.",
                                       due_date=now + timedelta(days=4), max_score=20, created_by=physics.teacher)
        a4.groups.add(physics.groups.first())
        for i, s in enumerate(students[:8]):
            sub = AssignmentSubmission.objects.create(assignment=a2, student=s, text=f"Решение: x₁ = 2, x₂ = 3 … (работа ученика {s.first_name})",
                                                      submitted_at=now - timedelta(days=2))
            if i < 5:
                asvc.grade_submission(sub, algebra.teacher, 6 + i % 5, "Хорошая работа! Проверьте знак в уравнении №4." if i % 2 else "Отлично, всё верно.")
        for s in students[:3]:
            AssignmentSubmission.objects.create(assignment=a1, student=s, text="Все 10 уравнений решены, подробности в тетради.")
        AssignmentSubmission.objects.create(assignment=a3, student=students[0], text="print('Мой калькулятор возраста')\nname = input('Имя: ')\nyear = int(input('Год рождения: '))\nprint(name, 2026 - year)")

        # exams
        exam = Exam.objects.create(course=algebra, title="Тест: квадратные уравнения", description="10 минут, один правильный ответ, кроме отмеченных.",
                                   time_limit_minutes=10, available_from=now - timedelta(days=5), available_until=now + timedelta(days=10),
                                   max_attempts=2, is_published=True, created_by=algebra.teacher)
        qdata = [
            ("Чему равен дискриминант уравнения x² − 5x + 6 = 0?", "single", [("1", True), ("25", False), ("−1", False), ("49", False)], ""),
            ("Сколько корней имеет уравнение при D < 0?", "single", [("Ни одного действительного", True), ("Один", False), ("Два", False)], ""),
            ("Выберите корни уравнения x² − 5x + 6 = 0", "multiple", [("2", True), ("3", True), ("−2", False), ("6", False)], ""),
            ("Запишите сумму корней уравнения x² + 7x + 10 = 0", "text", [], "-7"),
            ("Объясните своими словами, что показывает дискриминант.", "text", [], ""),
        ]
        for i, (text, kind, options, ref) in enumerate(qdata, 1):
            q = Question.objects.create(exam=exam, text=text, kind=kind, order=i, points=2 if kind != "single" else 1, reference_answer=ref,
                                        explanation="Формула: D = b² − 4ac." if i == 1 else "")
            for j, (otext, correct) in enumerate(options):
                Answer.objects.create(question=q, text=otext, is_correct=correct, order=j)
        exam2 = Exam.objects.create(course=python, title="Основы Python", time_limit_minutes=15, is_published=True, available_from=now - timedelta(days=1),
                                    max_attempts=3, created_by=python.teacher)
        for i, (text, opts) in enumerate([("Какой тип у значения 3.14?", [("float", True), ("int", False), ("str", False)]),
                                          ("Как вывести текст на экран?", [("print()", True), ("echo", False), ("console.log()", False)]),
                                          ("Что вернёт len([1, 2, 3])?", [("3", True), ("2", False), ("6", False)])], 1):
            q = Question.objects.create(exam=exam2, text=text, kind="single", order=i)
            for j, (otext, correct) in enumerate(opts):
                Answer.objects.create(question=q, text=otext, is_correct=correct, order=j)
        # a couple of completed attempts
        for s in students[:4]:
            att = asvc.start_attempt(exam2, s)
            for k, q in enumerate(exam2.questions.all()):
                choice = q.answers.filter(is_correct=(k != 2 or s == students[0])).first()
                asvc.save_answer(att, q, [choice.pk])
            asvc.finish_attempt(att)

        # completed course + certificates
        for s in students[:3]:
            e = CourseEnrollment.objects.get(course=history, student=s)
            e.status, e.completed_at = "completed", now - timedelta(days=7)
            e.save()
            issue_certificate(e, issued_by=history.teacher)

        Announcement.objects.create(course=algebra, author=algebra.teacher, title="Онлайн-урок сегодня",
                                    body="Сегодня разбираем квадратные уравнения. Подготовьте вопросы по домашнему заданию!")
        Message.objects.create(sender=students[0], recipient=algebra.teacher, body="Здравствуйте! Можно уточнить задание №4?")
        Message.objects.create(sender=algebra.teacher, recipient=students[0], body="Здравствуйте, Самир! Да, там нужно использовать теорему Виета.")

        LibraryItem.objects.create(title="Таблица формул по алгебре", description="Шпаргалка: формулы сокращённого умножения, корни квадратного уравнения.",
                                   file=ContentFile(minimal_pdf("Algebra formulas"), name="algebra-formulas.pdf"), category=cats["Математика"],
                                   uploaded_by=algebra.teacher)
        LibraryItem.objects.create(title="Шаблон отчёта по лабораторной работе", description="Структура отчёта для курса физики.",
                                   file=ContentFile(minimal_pdf("Lab report template"), name="lab-report.pdf"), category=cats["Физика"],
                                   course=physics, visibility="course", uploaded_by=physics.teacher)

        for s in students:
            evaluate_achievements(s)
        from django.core.management import call_command

        call_command("seed_school")
        AuditLog.objects.create(actor=admin, action="seed", description="Demo data created")
        self.stdout.write(self.style.SUCCESS(
            "Demo data ready.\n  school teacher: nodira / School12345!\n  admin / {admin}\n  teachers: aziza, rustam, elena, farrukh / {teacher}\n  students: samir, madina, timur, … / {student}".format(**PASSWORDS)))
