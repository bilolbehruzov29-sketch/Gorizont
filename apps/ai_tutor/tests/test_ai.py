import json
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.ai_tutor import subtitles, youtube
from apps.ai_tutor.models import AIConversation, AIMessage, SubtitleTrack, VideoResource
from apps.core.testing import enroll, make_course, make_user

SRT = """1
00:00:01,000 --> 00:00:03,500
Plants use sunlight

2
00:00:03,600 --> 00:00:06,000
to make <i>glucose</i>.
"""
VTT = "WEBVTT\n\n00:01.000 --> 00:03.500\nHello &amp; welcome\n\n00:00:04.000 --> 00:00:05.000 align:start\nSecond line\n"


class SubtitleParsingTests(TestCase):
    def test_srt(self):
        cues = subtitles.parse_subtitles(SRT)
        self.assertEqual(cues, [{"start": 1.0, "end": 3.5, "text": "Plants use sunlight"}, {"start": 3.6, "end": 6.0, "text": "to make glucose."}])

    def test_vtt_and_roundtrip(self):
        cues = subtitles.parse_subtitles(VTT)
        self.assertEqual(cues[0]["text"], "Hello & welcome")
        self.assertEqual(subtitles.parse_subtitles(subtitles.to_vtt(cues)), cues)

    @mock.patch("apps.ai_tutor.subtitles.complete_json")
    def test_translation_keeps_timing(self, cj):
        cj.return_value = ({"translations": [{"i": 0, "text": "Растения используют солнечный свет"}, {"i": 1, "text": "чтобы создать глюкозу."}]}, {})
        cues, missing = subtitles.translate_cues(subtitles.parse_subtitles(SRT), "en", "ru")
        self.assertEqual(missing, 0)
        self.assertEqual(cues[0]["start"], 1.0)
        self.assertEqual(cues[1]["text"], "чтобы создать глюкозу.")


class YouTubeTests(TestCase):
    def test_helpers(self):
        self.assertEqual(youtube.extract_video_id("https://www.youtube.com/watch?v=rfscVS0vtbw&t=3"), "rfscVS0vtbw")
        self.assertEqual(youtube.extract_video_id("https://youtu.be/rfscVS0vtbw"), "rfscVS0vtbw")
        self.assertIsNone(youtube.extract_video_id("https://example.com"))
        self.assertEqual(youtube.parse_duration("PT1H2M3S"), 3723)

    def test_unconfigured_is_honest(self):
        with self.assertRaises(youtube.YouTubeUnavailable):
            youtube.search("x")

    @override_settings(YOUTUBE_API_KEY="k")
    @mock.patch("apps.ai_tutor.youtube.requests.get")
    def test_search(self, get):
        search = mock.Mock(status_code=200, json=lambda: {"items": [{"id": {"videoId": "abcdefghijk"}}]})
        videos = mock.Mock(status_code=200, json=lambda: {"items": [{"id": "abcdefghijk", "snippet": {"title": "Photosynthesis", "channelTitle": "Bio",
                                                                      "publishedAt": "2020-01-01T00:00:00Z", "thumbnails": {}}, "contentDetails": {"duration": "PT10M"}}]})
        get.side_effect = [search, videos]
        res = youtube.search("photosynthesis")
        self.assertEqual(res[0].duration_seconds, 600)
        self.assertEqual(get.call_args_list[0].kwargs["headers"]["X-Goog-Api-Key"], "k")
        self.assertNotIn("key", get.call_args_list[0].kwargs["params"])


class AITeacherTests(TestCase):
    def setUp(self):
        self.t = make_user("t", role="teacher")
        self.s = make_user("s")
        self.c = make_course(self.t)

    def test_not_configured_returns_503(self):
        self.client.force_login(self.s)
        r = self.client.post(reverse("ai_tutor:teacher_send"), {"message": "hi"}, content_type="application/json")
        self.assertEqual(r.status_code, 503)

    @override_settings(OPENAI_API_KEY="test")
    @mock.patch("apps.ai_tutor.services.llm.complete")
    def test_chat_with_lesson_context(self, complete):
        enroll(self.c, self.s)
        complete.return_value = ("**Ответ**", {"input_tokens": 10, "output_tokens": 5})
        self.client.force_login(self.s)
        lesson = self.c.lessons.first()
        r = self.client.post(reverse("ai_tutor:teacher_send"), {"message": "Объясни", "mode": "explain", "course": self.c.pk, "lesson": lesson.pk},
                             content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["message"]["content"], "**Ответ**")
        system = complete.call_args.args[0]
        self.assertIn("Lesson one content", system)
        self.assertEqual(AIMessage.objects.count(), 2)

    @override_settings(OPENAI_API_KEY="test")
    def test_context_must_be_accessible(self):
        self.client.force_login(self.s)  # not enrolled
        r = self.client.post(reverse("ai_tutor:teacher_send"), {"message": "x", "course": self.c.pk}, content_type="application/json")
        self.assertEqual(r.status_code, 403)

    @override_settings(OPENAI_API_KEY="test")
    @mock.patch("apps.ai_tutor.services.llm.complete")
    def test_ai_error_is_reported_and_history_clean(self, complete):
        from apps.ai_tutor.llm import AIError

        complete.side_effect = AIError("Сервис AI временно недоступен.")
        self.client.force_login(self.s)
        r = self.client.post(reverse("ai_tutor:teacher_send"), {"message": "x"}, content_type="application/json")
        self.assertEqual(r.status_code, 502)
        self.assertEqual(AIConversation.objects.count(), 0)

    @override_settings(OPENAI_API_KEY="test")
    @mock.patch("apps.ai_tutor.services.llm.complete_json")
    def test_quiz_to_exam(self, cj):
        cj.return_value = ({"title": "Q", "questions": [
            {"text": "2+2?", "kind": "single", "options": [{"text": "4", "correct": True}, {"text": "5", "correct": False}], "answer": "4", "explanation": ""},
            {"text": "Capital?", "kind": "text", "options": [], "answer": "Paris", "explanation": ""}]}, {})
        self.client.force_login(self.t)
        r = self.client.post(reverse("ai_tutor:teacher_send"), {"message": "test", "mode": "quiz"}, content_type="application/json")
        msg_id = r.json()["message"]["id"]
        r = self.client.post(reverse("ai_tutor:quiz_to_exam", args=[msg_id]), {"course": self.c.pk})
        exam = self.c.exams.get()
        self.assertFalse(exam.is_published)
        self.assertEqual(exam.questions.count(), 2)
        other = make_user("t2", role="teacher")
        self.client.force_login(other)
        self.assertEqual(self.client.post(reverse("ai_tutor:quiz_to_exam", args=[msg_id]), {"course": self.c.pk}).status_code, 404)


class VideoTutorTests(TestCase):
    def setUp(self):
        self.t = make_user("t", role="teacher")
        self.s = make_user("s")
        self.v = VideoResource.objects.create(youtube_id="abcdefghijk", title="V")

    def test_upload_requires_teacher_and_parses(self):
        self.client.force_login(self.s)
        f = SimpleUploadedFile("x.srt", SRT.encode())
        self.assertEqual(self.client.post(reverse("ai_tutor:upload_subtitles", args=["abcdefghijk"]), {"file": f, "language": "en"}).status_code, 403)
        self.client.force_login(self.t)
        f = SimpleUploadedFile("x.srt", SRT.encode())
        r = self.client.post(reverse("ai_tutor:upload_subtitles", args=["abcdefghijk"]), {"file": f, "language": "en"})
        self.assertEqual(r.status_code, 200)
        track = SubtitleTrack.objects.get()
        self.assertEqual(len(track.cues), 2)
        cues = self.client.get(reverse("ai_tutor:track_cues", args=["abcdefghijk", track.pk])).json()["cues"]
        self.assertEqual(cues[0]["text"], "Plants use sunlight")

    @override_settings(OPENAI_API_KEY="test")
    @mock.patch("apps.ai_tutor.subtitles.complete_json")
    def test_translate_endpoint_runs_task(self, cj):
        cj.return_value = ({"translations": [{"i": 0, "text": "Растения"}, {"i": 1, "text": "глюкоза"}]}, {})
        src = SubtitleTrack.objects.create(video=self.v, language="en", source="upload", status="ready", cues=subtitles.parse_subtitles(SRT))
        self.client.force_login(self.s)
        r = self.client.post(reverse("ai_tutor:translate", args=["abcdefghijk"]), json.dumps({"track": src.pk}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        ru = SubtitleTrack.objects.get(language="ru")
        self.assertEqual(ru.status, "ready")  # eager celery in tests
        self.assertEqual([c["text"] for c in ru.cues], ["Растения", "глюкоза"])
        self.assertEqual(ru.cues[0]["start"], 1.0)

    def test_stt_not_configured(self):
        self.client.force_login(self.t)
        r = self.client.post(reverse("ai_tutor:stt", args=["abcdefghijk"]), {})
        self.assertEqual(r.status_code, 503)

    @override_settings(STT_ENABLED=True, OPENAI_API_KEY="test")
    @mock.patch("apps.ai_tutor.llm._client")
    def test_stt_creates_track(self, client):
        client.return_value.audio.transcriptions.create.return_value = mock.Mock(
            model_dump=lambda: {"language": "english", "segments": [{"start": 0, "end": 2.5, "text": " Hi there"}]})
        self.client.force_login(self.t)
        audio = SimpleUploadedFile("a.mp3", b"ID3fakeaudio", content_type="audio/mpeg")
        r = self.client.post(reverse("ai_tutor:stt", args=["abcdefghijk"]), {"file": audio, "rights": "1"})
        self.assertEqual(r.status_code, 200, r.content)
        t = SubtitleTrack.objects.get(source="stt")
        self.assertEqual((t.status, t.language, t.cues[0]["text"]), ("ready", "en", "Hi there"))

    def test_video_page_without_youtube_key(self):
        self.client.force_login(self.s)
        r = self.client.get(reverse("ai_tutor:video", args=["abcdefghijk"]))
        self.assertContains(r, "yt-player")


class AIContextTests(TestCase):
    def setUp(self):
        from apps.school.tests.test_school import school_fixture

        self.school, self.algebra, self.physics, self.a, self.b, self.tuser, self.teacher, self.s1, self.s2 = school_fixture()
        from apps.school.models import SchoolHomework

        self.hw = SchoolHomework.objects.create(school_class=self.a, subject=self.algebra, title="Решить №5", description="x² − 4 = 0",
                                                due_date=__import__("datetime").date(2030, 1, 1))

    @override_settings(OPENAI_API_KEY="test")
    @mock.patch("apps.ai_tutor.services.llm.complete")
    def test_school_context_prompt(self, complete):
        complete.return_value = ("ok", {})
        self.client.force_login(self.s1)
        r = self.client.post(reverse("ai_tutor:teacher_send"), {"message": "Помоги", "context": "school", "homework": self.hw.pk})
        self.assertEqual(r.status_code, 200, r.content)
        system = complete.call_args.args[0]
        self.assertIn("SCHOOL", system)
        self.assertIn("9 класса", system)
        self.assertIn("x² − 4 = 0", system)
        self.assertNotIn("LEARNING —", system)

    @override_settings(OPENAI_API_KEY="test")
    def test_other_class_homework_denied(self):
        self.client.force_login(self.s2)
        r = self.client.post(reverse("ai_tutor:teacher_send"), {"message": "x", "context": "school", "homework": self.hw.pk})
        self.assertEqual(r.status_code, 403)

    @override_settings(OPENAI_API_KEY="test")
    @mock.patch("apps.ai_tutor.services.llm.complete")
    def test_image_attachment_sent_as_block(self, complete):
        complete.return_value = ("Вижу задачу", {})
        self.client.force_login(self.s1)
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
        r = self.client.post(reverse("ai_tutor:teacher_send"), {"message": "Что тут?", "files": SimpleUploadedFile("task.png", png, content_type="image/png")})
        self.assertEqual(r.status_code, 200, r.content)
        last = complete.call_args.args[1][-1]["content"]
        self.assertEqual(last[0]["type"], "image")
        self.assertEqual(r.json()["user_message"]["attachments"][0]["name"], "task.png")
        att_url = r.json()["user_message"]["attachments"][0]["url"]
        self.client.force_login(self.s2)
        self.assertEqual(self.client.get(att_url).status_code, 404)

    @override_settings(OPENAI_API_KEY="test")
    def test_disguised_attachment_rejected(self):
        self.client.force_login(self.s1)
        r = self.client.post(reverse("ai_tutor:teacher_send"), {"message": "x", "files": SimpleUploadedFile("a.png", b"MZ\x90\x00evil")})
        self.assertEqual(r.status_code, 400)


class OpenAIClientTests(TestCase):
    """The OpenAI client converts neutral content blocks and never leaks the key."""

    def test_message_conversion(self):
        from apps.ai_tutor import llm

        msgs = llm.to_openai_messages("SYS", [
            {"role": "user", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAA"}},
                                         {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "BBB"}, "title": "t.pdf"},
                                         {"type": "text", "text": "Что тут?"}]},
            {"role": "assistant", "content": "Ответ"}])
        self.assertEqual(msgs[0], {"role": "system", "content": "SYS"})
        parts = msgs[1]["content"]
        self.assertEqual(parts[0], {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}})
        self.assertEqual(parts[1]["file"], {"filename": "t.pdf", "file_data": "data:application/pdf;base64,BBB"})
        self.assertEqual(parts[2], {"type": "text", "text": "Что тут?"})
        self.assertEqual(msgs[2], {"role": "assistant", "content": "Ответ"})

    @override_settings(OPENAI_API_KEY="sk-test", OPENAI_MODEL="gpt-test", OPENAI_REASONING_EFFORT="low")
    @mock.patch("apps.ai_tutor.llm.openai.OpenAI")
    def test_complete_json_uses_schema_and_model(self, OpenAI):
        from apps.ai_tutor import llm

        choice = mock.Mock(finish_reason="stop", message=mock.Mock(content='{"a": 1}', refusal=None))
        OpenAI.return_value.chat.completions.create.return_value = mock.Mock(choices=[choice], usage=mock.Mock(prompt_tokens=3, completion_tokens=4))
        data, usage = llm.complete_json("S", [{"role": "user", "content": "x"}], {"type": "object"})
        self.assertEqual((data, usage), ({"a": 1}, {"input_tokens": 3, "output_tokens": 4}))
        kw = OpenAI.return_value.chat.completions.create.call_args.kwargs
        self.assertEqual((kw["model"], kw["reasoning_effort"], kw["response_format"]["type"]), ("gpt-test", "low", "json_schema"))
        self.assertEqual(OpenAI.call_args.kwargs["api_key"], "sk-test")

    @override_settings(OPENAI_API_KEY="sk-test")
    @mock.patch("apps.ai_tutor.llm.openai.OpenAI")
    def test_refusal_is_reported(self, OpenAI):
        from apps.ai_tutor import llm

        choice = mock.Mock(finish_reason="stop", message=mock.Mock(content=None, refusal="no"))
        OpenAI.return_value.chat.completions.create.return_value = mock.Mock(choices=[choice], usage=None)
        with self.assertRaises(llm.AIError):
            llm.complete("S", [{"role": "user", "content": "x"}])

    @override_settings(OPENAI_API_KEY="sk-secret-value")
    def test_key_not_in_html(self):
        u = make_user("keycheck", role="admin")
        self.client.force_login(u)
        for url in ("/manage/settings/", "/ai/teacher/", "/dashboard/"):
            self.assertNotIn("sk-secret-value", self.client.get(url).content.decode())
