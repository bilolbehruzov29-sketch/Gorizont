from django.contrib import admin

from .models import LiveClass, LiveClassParticipant, LiveChatMessage, LiveRecording

admin.site.register(LiveClass)
admin.site.register(LiveClassParticipant)
admin.site.register(LiveChatMessage)
admin.site.register(LiveRecording)
