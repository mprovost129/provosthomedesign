from datetime import datetime, timezone as utc_timezone
from unittest.mock import patch

from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, override_settings

from .middleware import SubdomainURLRoutingMiddleware


@override_settings(
    ALLOWED_HOSTS=["www.provosthomedesign.com", "web.provosthomedesign.com"],
    WEB_DESIGN_HOST="web.provosthomedesign.com",
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class HolidayNoticeTests(SimpleTestCase):
    def render_page(self, at, host="www.provosthomedesign.com", template="base.html"):
        request = RequestFactory().get("/", HTTP_HOST=host)
        request.session = {}
        with patch("core.context_processors.timezone.now", return_value=datetime.fromisoformat(at).replace(tzinfo=utc_timezone.utc)):
            render = SubdomainURLRoutingMiddleware(lambda req: render_to_string(template, request=req))
            return render(request)

    def test_notice_uses_eastern_dates_and_expires_on_reopening(self):
        before = "2026-12-24T04:59:00"
        starts = "2026-12-24T05:00:00"
        last_closed = "2027-01-03T04:59:00"
        sunday = "2027-01-04T04:59:00"
        after = "2027-01-04T05:00:00"
        for at, visible in ((before, False), (starts, True), (last_closed, True), (sunday, True), (after, False)):
            with self.subTest(at=at):
                self.assertEqual("Holiday office closure:" in self.render_page(at), visible)

    def test_client_shell_shows_same_notice_as_public_site(self):
        template = "workqueue/client_base.html"
        self.assertIn("Holiday office closure:", self.render_page("2026-12-25T12:00:00", template=template))
        self.assertNotIn("Holiday office closure:", self.render_page("2027-01-04T12:00:00", template=template))

    def test_other_brand_does_not_show_notice(self):
        self.assertNotIn("Holiday office closure:", self.render_page(
            "2026-12-25T12:00:00", host="web.provosthomedesign.com"
        ))

    def test_project_confirmation_adjusts_response_timing_only_during_notice(self):
        template = "pages/project_thanks.html"
        holiday = self.render_page("2026-12-25T12:00:00", template=template)
        regular = self.render_page("2027-01-04T12:00:00", template=template)
        self.assertIn("Your project request is in", holiday)
        self.assertIn("follow up after the office reopens Monday, January 4", holiday)
        self.assertNotIn("typically within one business day", holiday)
        self.assertIn("typically within one business day", regular)
