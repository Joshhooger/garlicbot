import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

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

    def test_save_processing_questions(self):
        for text in ("bro why is the resigne and encrypt down",
                     "Does adding saves work without priority?",
                     "is resigning offline", "why is encryption not working",
                     "can i decrypt without paying", "save garage is down"):
            with self.subTest(text=text):
                self.assertTrue(autoresponse.matches(text, []))
        for text in ("if any one can sign here", "man its down",
                     "my internet is down", "priority mail without paying"):
            with self.subTest(text=text):
                self.assertFalse(autoresponse.matches(text, []))

    def test_short_free_questions(self):
        for text in ("free", "FREE?", "free ?"):
            self.assertEqual(autoresponse.match_key(text, []), "free")
        for text in ("eta for free ?", "any ETA for free", "free eta", "eta on the free queue"):
            self.assertEqual(autoresponse.match_key(text, []), "reopening")
        self.assertIsNone(autoresponse.match_key("free shipping", []))
        self.assertIsNone(autoresponse.match_key("eta for free games", []))
        self.assertIsNone(autoresponse.match_key("free", [], False))


class EditorAccessTests(unittest.TestCase):
    def test_owner_and_delegated_access(self):
        owner = 123456789012345678
        editor = 234567890123456789
        with patch.dict(os.environ, {"GARLICBOT_PRIMARY_OWNER_ID": str(owner)}, clear=False):
            settings = dict(autoresponse.DEFAULTS)
            with patch.object(autoresponse, "load", return_value=settings), patch.object(autoresponse, "save"):
                interaction = SimpleNamespace(guild=None, user=SimpleNamespace(id=owner))
                self.assertTrue(autoresponse.editor_authorized(interaction, owner_only=True))
                interaction.user.id = editor
                self.assertFalse(autoresponse.editor_authorized(interaction))
                autoresponse.change_access(str(editor), True)
                self.assertTrue(autoresponse.editor_authorized(interaction))
                self.assertFalse(autoresponse.editor_authorized(interaction, owner_only=True))
                self.assertFalse(autoresponse.editor_authorized(interaction, actor=owner))
                interaction.guild = object()
                self.assertFalse(autoresponse.editor_authorized(interaction))
                interaction.guild = None
                autoresponse.change_access(str(editor), False)
                self.assertFalse(autoresponse.editor_authorized(interaction))
                with self.assertRaises(ValueError):
                    autoresponse.change_access(str(owner), False)
                with self.assertRaises(ValueError):
                    autoresponse.edit_setting("editor_ids", str(editor))
                with self.assertRaises(ValueError):
                    autoresponse.reset_setting("editor_ids")
