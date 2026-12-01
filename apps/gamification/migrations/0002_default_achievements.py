from django.db import migrations

DEFAULTS = [
    ("first-lesson", "Первый шаг", "Пройдите первый урок", "bi-flag", "#5b5bf7", "lessons_completed", 1, 20),
    ("ten-lessons", "Усердный ученик", "Пройдите 10 уроков", "bi-journal-check", "#4845e4", "lessons_completed", 10, 100),
    ("fifty-lessons", "Марафонец знаний", "Пройдите 50 уроков", "bi-rocket-takeoff", "#7c3aed", "lessons_completed", 50, 300),
    ("first-course", "Выпускник", "Завершите первый курс", "bi-mortarboard", "#0f9488", "courses_completed", 1, 200),
    ("three-courses", "Многогранный", "Завершите 3 курса", "bi-stars", "#0d9488", "courses_completed", 3, 500),
    ("first-homework", "Домашка сдана", "Сдайте первое домашнее задание", "bi-clipboard-check", "#d97706", "assignments_submitted", 1, 20),
    ("ten-homework", "Ответственный", "Сдайте 10 домашних заданий", "bi-clipboard2-data", "#b45309", "assignments_submitted", 10, 150),
    ("first-exam", "Экзамен сдан", "Сдайте первый тест", "bi-ui-checks", "#e11d48", "exams_passed", 1, 50),
    ("perfect-exam", "Отличник", "Наберите 100% в тесте", "bi-trophy", "#f59e0b", "perfect_exams", 1, 150),
    ("ai-curious", "Любознательный", "Задайте 10 вопросов AI Teacher", "bi-chat-heart", "#8b5cf6", "ai_questions", 10, 50),
    ("video-learner", "Киноман знаний", "Посмотрите 5 образовательных видео", "bi-play-btn", "#0284c7", "videos_watched", 5, 50),
    ("live-participant", "На связи", "Посетите 3 онлайн-урока", "bi-camera-video", "#059669", "live_classes", 3, 80),
    ("streak-7", "Неделя без пропусков", "Учитесь 7 дней подряд", "bi-fire", "#ef4444", "streak_days", 7, 150),
]


def create(apps, schema_editor):
    Achievement = apps.get_model("gamification", "Achievement")
    for code, name, desc, icon, color, criterion, threshold, xp in DEFAULTS:
        Achievement.objects.update_or_create(code=code, defaults=dict(
            name=name, description=desc, icon=icon, color=color, criterion=criterion, threshold=threshold, xp_reward=xp))


class Migration(migrations.Migration):
    dependencies = [("gamification", "0001_initial")]
    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
