import unittest

from router import route_message, CHAT, PLANNER


class RouteMessageTests(unittest.TestCase):
    def test_greetings_and_small_talk_skip_the_planner(self):
        for text in ["hello", "Hi", "hey jarvis", "good morning", "thanks", "thank you!",
                     "how are you?", "how are you doing today", "ok", "good night"]:
            with self.subTest(text=text):
                self.assertEqual(route_message(text), CHAT)

    def test_memory_statements_still_use_the_planner(self):
        for text in ["I like tea", "remember that I like tea", "store it: my dog is Max",
                     "forget my old address"]:
            with self.subTest(text=text):
                self.assertEqual(route_message(text), PLANNER)

    def test_reminder_alarm_and_wipe_words_use_the_planner(self):
        for text in ["set a reminder for 5pm", "hi, set an alarm for 7", "wipe everything",
                     "hello, delete my files"]:
            with self.subTest(text=text):
                self.assertEqual(route_message(text), PLANNER)

    def test_action_requests_use_the_planner(self):
        for text in ["open notepad", "search the internet for tavily", "stop", "cancel that"]:
            with self.subTest(text=text):
                self.assertEqual(route_message(text), PLANNER)

    def test_anything_unrecognised_defaults_to_the_planner(self):
        for text in ["what's the capital of France", "", "   ", "x" * 500]:
            with self.subTest(text=text[:20]):
                self.assertEqual(route_message(text), PLANNER)


if __name__ == "__main__":
    unittest.main()
