from django.test import TestCase, override_settings
from officehours_api.models import GlobalQueueSetting, Queue,get_default_allowed_backends

SETTING_VALUE = ["zoom"]
DB_VALUE = ["in person"]

class DefaultAllowedBackendsTests(TestCase):
    def test_falls_back_to_default_when_no_global_defined(self):
        GlobalQueueSetting.objects.all().delete()
        with override_settings(DEFAULT_ALLOWED_BACKENDS=SETTING_VALUE):
            self.assertEqual(get_default_allowed_backends(), SETTING_VALUE)

    def test_global_row_overrides_setting(self):
        GlobalQueueSetting.objects.create(allowed_backends=DB_VALUE)
        with override_settings(DEFAULT_ALLOWED_BACKENDS=SETTING_VALUE):
            self.assertEqual(get_default_allowed_backends(), DB_VALUE)

    def test_new_queue_gets_global_default(self):
        GlobalQueueSetting.objects.create(allowed_backends=DB_VALUE)
        with override_settings(DEFAULT_ALLOWED_BACKENDS=SETTING_VALUE):
            queue = Queue.objects.create(name="q")
        self.assertEqual(queue.allowed_backends, DB_VALUE)

    def test_existing_queue_unchanged_when_global_changes(self):
        with override_settings(DEFAULT_ALLOWED_BACKENDS=SETTING_VALUE):
            queue = Queue.objects.create(name="q")
        GlobalQueueSetting.objects.create(allowed_backends=DB_VALUE)
        queue.refresh_from_db()
        self.assertEqual(queue.allowed_backends, SETTING_VALUE)