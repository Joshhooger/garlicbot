import unittest

from garlicbot import autoresponse, media_moderation


class AutoResponseTests(unittest.TestCase):
    def test_queue_phrases(self):
        triggers = autoresponse.DEFAULTS["triggers"]
        self.assertTrue(autoresponse.matches("Garlic is downed, any other way?", triggers))
        self.assertTrue(autoresponse.matches("When is the FREE QUEUE coming back?", triggers))
        self.assertFalse(autoresponse.matches("I love garlic bread", triggers))

    def test_editable_triggers(self):
        self.assertFalse(autoresponse.matches("free queue", ["custom phrase"]))
        self.assertTrue(autoresponse.matches("CUSTOM phrase!", ["custom phrase"]))

    def test_media_categories(self):
        for category in ("gore", "feces", "safe", "uncertain"):
            self.assertEqual(media_moderation.parse_category('{"category":"' + category + '"}'), category)
        self.assertEqual(media_moderation.parse_category('{"category":"sexual"}'), "uncertain")
        self.assertEqual(media_moderation.parse_category("invalid"), "uncertain")

    def test_safe_defaults(self):
        self.assertEqual(media_moderation.DEFAULTS["mode"], "off")
        self.assertEqual(media_moderation.DEFAULTS["minutes"], 15)
