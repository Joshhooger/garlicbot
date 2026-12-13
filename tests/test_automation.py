import unittest

from garlicbot import autoresponse


class AutoResponseTests(unittest.TestCase):
    def test_queue_phrases(self):
        triggers = autoresponse.DEFAULTS["triggers"]
        self.assertTrue(autoresponse.matches("Garlic is downed, any other way?", triggers))
        self.assertTrue(autoresponse.matches("When is the FREE QUEUE coming back?", triggers))
        self.assertFalse(autoresponse.matches("I love garlic bread", triggers))

    def test_editable_triggers(self):
        self.assertFalse(autoresponse.matches("free queue", ["custom phrase"], False))
        self.assertTrue(autoresponse.matches("free queue", ["custom phrase"], True))
        self.assertTrue(autoresponse.matches("CUSTOM phrase!", ["custom phrase"]))

    def test_natural_questions(self):
        for text in ("is garlic down", "when is free going to be back up",
                     "when is free coming back", "is free working again",
                     "why is garlic not working", "when will free be available"):
            with self.subTest(text=text):
                self.assertTrue(autoresponse.matches(text, []))
        self.assertFalse(autoresponse.matches("free games are back", []))
        self.assertFalse(autoresponse.matches("is garlic down", [], False))
        self.assertTrue(autoresponse.matches("is garlic down", ["is garlic down"], False))
