from django.contrib import admin

from .models import AIConversation, AIMessage, AIRecommendation, VideoResource, SubtitleTrack, VideoWatchHistory, VideoSearch

admin.site.register(AIConversation)
admin.site.register(AIMessage)
admin.site.register(AIRecommendation)
admin.site.register(VideoResource)
admin.site.register(SubtitleTrack)
admin.site.register(VideoWatchHistory)
admin.site.register(VideoSearch)
