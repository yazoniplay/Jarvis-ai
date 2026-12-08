"""Integration tests with fake Groq / Fish Audio providers. Run: python -m unittest discover tests"""
import io, json, os, sys, tempfile, threading, time, unittest, urllib.request, urllib.error
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

tmp = tempfile.mkdtemp()
os.environ.update(JARVIS_DATA=tmp, JARVIS_PC_AUDIO="0", GROQ_API_KEY="gsk_test", GEMINI_API_KEY="gemini_test", FISH_AUDIO_API_KEY="fk", FISH_AUDIO_VOICE_MODEL_ID="vm")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import server  # noqa: E402

SCRIPT = []      # queued fake Groq streaming replies
GEMINI_SCRIPT = []  # queued Gemini replies: dict(content=..., tools=[(name,args)])
SEEN = {"bodies": [], "gemini_bodies": [], "tts": []}


class Fake(BaseHTTPRequestHandler):
    log_message = lambda *a: None

    def do_GET(self):
        d = json.dumps({"data": [{"id": "llama-3.3-70b-versatile"}, {"id": "whisper-large-v3"}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/tts"):
            SEEN["tts"].append((body["text"], body["reference_id"], self.headers.get("model")))
            self.send_response(200); self.send_header("Content-Length", "4"); self.end_headers(); self.wfile.write(b"RIFF"); return
        if "/openai/chat/completions" in self.path:
            SEEN["gemini_bodies"].append(body)
            r = GEMINI_SCRIPT.pop(0) if GEMINI_SCRIPT else {"content": "No tools needed."}
            calls = [{"id": f"g{i}", "type": "function",
                      "function": {"name": name, "arguments": json.dumps(args)},
                      **({"extra_content": r["tool_call_extra_content"][i]}
                         if i < len(r.get("tool_call_extra_content", [])) else {})}
                     for i, (name, args) in enumerate(r.get("tools", []))]
            payload = {"choices": [{"message": {"role": "assistant", "content": r.get("content"),
                                                  **({"tool_calls": calls} if calls else {})}}]}
            raw = json.dumps(payload).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            return
        SEEN["bodies"].append(body)
        r = SCRIPT.pop(0) if SCRIPT else {"content": "Done."}
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        w = lambda delta: self.wfile.write(("data: " + json.dumps({"choices": [{"delta": delta}]}) + "\n\n").encode())
        for word in (r.get("content") or "").split(" "):
            if word: w({"content": word + " "})
        for i, (n, a) in enumerate(r.get("tools", [])):
            w({"tool_calls": [{"index": i, "id": f"c{i}", "function": {"name": n, "arguments": json.dumps(a)}}]})
        self.wfile.write(b"data: [DONE]\n\n")


def serve(handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler); s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start(); return s


fake = serve(Fake); jarvis = server.make_server("127.0.0.1", 0)
threading.Thread(target=jarvis.serve_forever, daemon=True).start()
os.environ["GROQ_BASE"] = f"http://127.0.0.1:{fake.server_port}/v1"
os.environ["GEMINI_BASE"] = f"http://127.0.0.1:{fake.server_port}/v1beta/openai"
os.environ["FISH_BASE"] = f"http://127.0.0.1:{fake.server_port}/v1"
BASE = f"http://127.0.0.1:{jarvis.server_port}"


def call(method, path, body=None, token=True, stream=False, on_event=None):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Content-Type": "application/json", **({"X-Token": server.TOKEN} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            if stream:
                evs = []
                for line in r:
                    ev = json.loads(line); evs.append(ev)
                    if on_event: on_event(ev)
                return evs
            raw = r.read()
            return json.loads(raw) if r.headers["Content-Type"] == "application/json" else raw
    except urllib.error.HTTPError as e:
        return {"_status": e.code, **json.loads(e.read() or b"{}")}


class T(unittest.TestCase):
    def setUp(self):
        SCRIPT.clear(); GEMINI_SCRIPT.clear()
        SEEN["bodies"].clear(); SEEN["gemini_bodies"].clear(); SEEN["tts"].clear()
        for f in ("memory.json", "notes.json", "schedules.json", "hist.json", "summary.json"):
            server.jsave(f, [] if f != "summary.json" else "")
        server.HIST.clear()
        with server._GROQ_KEY_LOCK:
            server._GROQ_KEY_INDEX = 0

    def test_auth_required(self):
        self.assertEqual(call("GET", "/api/state", token=False)["_status"], 401)
        self.assertEqual(call("POST", "/api/chat", {"text": "hi"}, token=False)["_status"], 401)

    def test_streaming_chat_and_context(self):
        SCRIPT.append({"content": "Good evening. All systems nominal."})
        evs = call("POST", "/api/chat", {"text": "hello"}, stream=True)
        self.assertEqual("".join(e["v"] for e in evs if e["t"] == "text").strip(), "Good evening. All systems nominal.")
        self.assertEqual(evs[-1]["t"], "done")
        self.assertNotIn("tools", SEEN["bodies"][-1])  # Groq is chat-only; Gemini owns tool routing
        SCRIPT.append({"content": "Again."})
        call("POST", "/api/chat", {"text": "second"}, stream=True)
        roles = [m["role"] for m in SEEN["bodies"][-1]["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "user"])       # multi-turn context kept
        self.assertIn("Current local time", SEEN["bodies"][-1]["messages"][0]["content"])

    def test_explicit_action_detection_distinguishes_commands_from_questions(self):
        self.assertTrue(server.is_explicit_action_request("can you open youtube and search for minecraft"))
        self.assertTrue(server.is_explicit_action_request("open notepad and make a game"))
        self.assertFalse(server.is_explicit_action_request("what apps can you open?"))
        self.assertFalse(server.is_explicit_action_request("hello"))

    def test_explicit_desktop_request_forces_gemini_tool_call(self):
        server.HIST.append({"role": "user", "content": "can you open youtube and search for minecraft"})
        GEMINI_SCRIPT.append({"tools": [("computer_task", {"steps": [{"action": "browser_open", "url": "https://www.youtube.com/results?search_query=minecraft"}]})]})
        GEMINI_SCRIPT.append({"content": "The browser task is ready for approval."})
        with patch.object(server, "exec_tool", return_value={"ok": True, "steps_completed": 1}) as execute:
            server.gemini_task_turn("can you open youtube and search for minecraft", lambda event: None, {})
        self.assertEqual(SEEN["gemini_bodies"][0]["tool_choice"], "required")
        self.assertEqual(execute.call_args.args[0]["function"]["name"], "computer_task")

    def test_approved_computer_plan_does_not_prompt_again_for_tainted_steps(self):
        server.TAINT["tainted"] = True
        confirmations = []
        ctx = {"confirm": lambda tool, args, emit: confirmations.append((tool["name"], args)) or True}
        call_spec = {"function": {"name": "computer_task", "arguments": json.dumps({
            "steps": [{"action": "browser_snapshot"}, {"action": "browser_click_text", "text": "Publish"}]
        })}}
        with patch.object(server, "run_computer_task", return_value={"ok": True, "steps_completed": 2}) as run:
            result = server.exec_tool(call_spec, ctx, lambda event: None)
        self.assertTrue(result["ok"])
        self.assertEqual(len(confirmations), 1)
        self.assertEqual(confirmations[0][0], "computer_task")
        self.assertEqual(run.call_count, 1)
        server.TAINT["tainted"] = False

    def test_gemini_thought_signature_is_preserved_across_tool_rounds(self):
        signature = {"google": {"thought_signature": "opaque-gemini-signature"}}
        GEMINI_SCRIPT.append({
            "tools": [("computer_task", {"steps": [{"action": "launch_app", "name": "notepad"}]})],
            "tool_call_extra_content": [signature],
        })
        GEMINI_SCRIPT.append({"content": "The task result is ready."})
        with patch.object(server, "exec_tool", return_value={"ok": True, "steps_completed": 1}):
            server.gemini_task_turn("open notepad", lambda event: None, {})
        follow_up = SEEN["gemini_bodies"][1]["messages"]
        assistant_tool_message = next(
            message for message in follow_up
            if message.get("role") == "assistant" and message.get("tool_calls")
        )
        self.assertEqual(assistant_tool_message["tool_calls"][0]["extra_content"], signature)
        self.assertEqual(assistant_tool_message["tool_calls"][0]["id"], "g0")

    def test_explicit_action_engine_failure_is_not_hidden_by_groq(self):
        events = []
        with patch.object(server, "gemini_task_turn", side_effect=RuntimeError("Gemini HTTP 404: model not found")):
            with patch.object(server, "groq_stream") as chat:
                server.run_turn("open youtube and search for minecraft", events.append, {})
                chat.assert_not_called()
        answer = "".join(event.get("v", "") for event in events if event.get("t") == "text")
        self.assertIn("Gemini task engine failed", answer)
        self.assertIn("model not found", answer)

    def test_remember_persists_and_is_used(self):
        GEMINI_SCRIPT.append({"tools": [("remember", {"text": "User prefers tea", "category": "preference"})]})
        GEMINI_SCRIPT.append({"content": "Memory saved."})
        SCRIPT.append({"content": "Noted."})
        call("POST", "/api/chat", {"text": "I like tea"}, stream=True)
        self.assertEqual(server.jload("memory.json", [])[0]["text"], "User prefers tea")
        SCRIPT.append({"content": "ok"})
        call("POST", "/api/chat", {"text": "what do I like"}, stream=True)
        self.assertIn("User prefers tea", SEEN["bodies"][-1]["messages"][0]["content"])

    def test_remember_refuses_credentials(self):
        GEMINI_SCRIPT.append({"tools": [("remember", {"text": "my api_key = abc123"})]})
        GEMINI_SCRIPT.append({"content": "The memory operation was rejected."})
        SCRIPT.append({"content": "no"})
        call("POST", "/api/chat", {"text": "store it"}, stream=True)
        self.assertEqual(server.jload("memory.json", []), [])
        self.assertIn("Refusing", SEEN["gemini_bodies"][-1]["messages"][-1]["content"])

    def test_open_url_rejects_non_http(self):
        GEMINI_SCRIPT.append({"tools": [("open_url", {"url": "file:///etc/passwd"})]})
        GEMINI_SCRIPT.append({"content": "The URL was rejected."}); SCRIPT.append({"content": "no"})
        evs = call("POST", "/api/chat", {"text": "open it"}, stream=True)
        self.assertFalse([e for e in evs if e["t"] == "action"])
        GEMINI_SCRIPT.append({"tools": [("open_url", {"url": "https://example.com"})]})
        GEMINI_SCRIPT.append({"content": "The browser request was sent."}); SCRIPT.append({"content": "Opened."})
        evs = call("POST", "/api/chat", {"text": "open example"}, stream=True)
        self.assertEqual([e for e in evs if e["t"] == "action"][0]["v"]["url"], "https://example.com")

    def test_confirmation_required_and_deny(self):
        server.jsave("notes.json", [{"id": "1", "text": "keep me"}])
        for approve, expected in ((False, 1), (True, 0)):
            server.jsave("notes.json", [{"id": "1", "text": "keep me"}])
            GEMINI_SCRIPT.append({"tools": [("delete_all_notes", {})]})
            GEMINI_SCRIPT.append({"content": "The note deletion result is ready."})
            SCRIPT.append({"content": "Finished."})

            def on(ev, approve=approve):
                if ev["t"] == "confirm": call("POST", "/api/confirm", {"id": ev["id"], "approve": approve})
            evs = call("POST", "/api/chat", {"text": "wipe notes"}, stream=True, on_event=on)
            self.assertTrue([e for e in evs if e["t"] == "confirm"])
            self.assertEqual(len(server.jload("notes.json", [])), expected)

    def test_schedule_created_fires_and_is_saved(self):
        GEMINI_SCRIPT.append({"tools": [("add_schedule", {"label": "Wake up", "time": "07:00", "days": [1, 2, 3, 4, 5]})]})
        GEMINI_SCRIPT.append({"content": "The schedule was created."})
        SCRIPT.append({"content": "Set."})
        call("POST", "/api/chat", {"text": "wake me at 7 on weekdays"}, stream=True)
        s = server.jload("schedules.json", [])
        self.assertEqual((s[0]["time"], s[0]["days"]), ("07:00", [1, 2, 3, 4, 5]))
        sat, mon = datetime(2026, 12, 12, 7, 0), datetime(2026, 12, 7, 7, 0)   # Saturday / Monday
        self.assertEqual(server.due_schedules(sat), [])
        due = server.due_schedules(mon)
        self.assertEqual(len(due), 1)
        self.assertEqual(server.due_schedules(mon), [])                         # no double fire in the same minute
        SCRIPT.append({"content": "Good morning. It is seven o'clock."})
        server.fire(due[0])
        ev = call("GET", "/api/state?since=0")["events"]
        self.assertIn("Good morning", ev[-1]["text"])
        self.assertIn("Scheduled trigger", SEEN["bodies"][-1]["messages"][-1]["content"])

    def test_one_shot_schedule_removed_after_firing(self):
        server.jsave("schedules.json", [{"id": "x", "label": "once", "time": "09:30", "days": [], "repeat": False, "prompt": "p", "last": ""}])
        self.assertEqual(len(server.due_schedules(datetime(2026, 12, 7, 9, 30))), 1)
        self.assertEqual(server.jload("schedules.json", []), [])

    def test_voice_uses_configured_voice_and_model(self):
        self.assertEqual(call("POST", "/api/tts", {"text": "Hello."}), b"RIFF")
        self.assertEqual(SEEN["tts"][-1], ("Hello.", "vm", "s2.1-pro-free"))

    def test_status_never_leaks_keys_and_lists_models(self):
        server._status_cache["t"] = 0
        st = call("GET", "/api/status")
        self.assertTrue(st["groq"]["ok"]); self.assertEqual(st["groq"]["models"], ["llama-3.3-70b-versatile"])
        self.assertTrue(st["gemini"]["configured"])
        self.assertEqual(st["gemini"]["model"], "gemini-3.5-flash-lite")
        self.assertNotIn("gsk_test", json.dumps(st)); self.assertNotIn("gemini_test", json.dumps(st))

    def test_groq_rate_limit_falls_back_to_gemini_for_chat(self):
        payload = {"choices": [{"message": {"content": "Gemini fallback is online."}}]}
        chunks = []
        with patch.object(server, "groq_request", side_effect=RuntimeError(
            "All configured Groq keys failed: key slot 1: HTTP 429 (rate limited)"
        )), patch.object(server, "gemini_request",
                         return_value=io.BytesIO(json.dumps(payload).encode())) as fallback:
            result = server.groq_stream("hello", chunks.append, "")
        self.assertEqual(result["content"], "Gemini fallback is online.")
        self.assertEqual("".join(chunks), result["content"])
        body = fallback.call_args.args[0]
        self.assertEqual(body["model"], "gemini-3.5-flash-lite")
        self.assertNotIn("tools", body)
        self.assertIn("CHAT-ONLY MODE", body["messages"][0]["content"])

    def test_interrupted_tool_call_history_is_repaired(self):
        server.HIST.extend([{"role": "user", "content": "a"}, {"role": "assistant", "content": None, "tool_calls": [{"id": "z", "type": "function", "function": {"name": "get_time", "arguments": "{}"}}]}])
        self.assertEqual([m["role"] for m in server.clean(server.HIST)], ["user"])

    def test_sentence_splitter(self):
        out, rest = server.split_sentences("Hello there. It is 7.30 now! Next", False)
        self.assertEqual(out, ["Hello there.", "It is 7.30 now!"]); self.assertEqual(rest, "Next")

    def test_settings_persist_and_clamp(self):
        r = call("PUT", "/api/settings", {"temperature": 9, "speed": 0.1, "model": "m"})
        self.assertEqual((r["temperature"], r["speed"]), (2.0, 0.5))
        self.assertEqual(call("GET", "/api/settings")["model"], "m")


if __name__ == "__main__":
    unittest.main()
