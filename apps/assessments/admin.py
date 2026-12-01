from django.contrib import admin

from .models import Assignment, AssignmentSubmission, Exam, Question, Answer, ExamAttempt, AttemptAnswer, Grade

admin.site.register(Assignment)
admin.site.register(AssignmentSubmission)
admin.site.register(Exam)
admin.site.register(Question)
admin.site.register(Answer)
admin.site.register(ExamAttempt)
admin.site.register(AttemptAnswer)
admin.site.register(Grade)
