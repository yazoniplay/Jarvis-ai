"""Upload a video to YouTube through the user's own browser.

JARVIS opens YouTube Studio in the browser the user already uses and drives it the same way as
other browser steps. No YouTube API key or OAuth client is needed, and the upload runs under the
user's own Google sign-in. Each upload needs one approval that shows the file, title, description
and visibility. Videos are private unless the user chooses otherwise.

Known limits: Studio's page labels are matched by visible text, so a label change or a different
language breaks the flow at that step. The flow stops at the first failed step and never publishes
after a failure.
"""
from safety import check_upload_path

STUDIO_URL = "https://studio.youtube.com/"
VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi")
VISIBILITIES = ("private", "unlisted", "public")
MAX_TITLE_CHARS = 100
MAX_DESCRIPTION_CHARS = 5000
UPLOAD_TIME_LIMIT_SECONDS = 1200
PROCESSING_WAIT_MS = 20000


def validate_upload(args, jarvis_root, data_dir):
    """Return a normalised upload spec, or raise ValueError / FileNotFoundError."""
    path = check_upload_path(args.get("path"), jarvis_root, data_dir)
    if not path.lower().endswith(VIDEO_EXTENSIONS):
        raise ValueError("YouTube uploads need a video file (" + ", ".join(VIDEO_EXTENSIONS) + ").")
    title = str(args.get("title") or "").strip()
    if not title:
        raise ValueError("An upload needs a title.")
    if len(title) > MAX_TITLE_CHARS:
        raise ValueError("The title can be at most %d characters." % MAX_TITLE_CHARS)
    if "\n" in title or "\r" in title:
        raise ValueError("The title must be one line.")
    description = str(args.get("description") or "")
    if len(description) > MAX_DESCRIPTION_CHARS:
        raise ValueError("The description can be at most %d characters." % MAX_DESCRIPTION_CHARS)
    visibility = str(args.get("visibility") or "private").strip().lower()
    if visibility not in VISIBILITIES:
        raise ValueError("Visibility must be private, unlisted or public.")
    if args.get("made_for_kids"):
        raise ValueError("Made-for-kids uploads are not supported yet. Set this in YouTube Studio.")
    return {"path": path, "title": title, "description": description,
            "visibility": visibility, "made_for_kids": False}


def describe_upload(spec):
    """Full approval text. Shown verbatim before anything runs."""
    description = spec["description"].strip() or "(none)"
    if len(description) > 300:
        description = description[:300] + "..."
    return "\n".join([
        "Upload to YouTube? Studio opens in your browser and the upload runs under your Google sign-in.",
        "File: " + spec["path"],
        "Title: " + spec["title"],
        "Description: " + description,
        "Visibility: " + spec["visibility"].capitalize(),
        "Made for kids: no",
        "Nothing is published before the final step, and that step is the one shown in the plan.",
    ])


def upload_steps(spec):
    """The browser steps for one upload, in order. Publish or Save is always last."""
    visibility = spec["visibility"]
    steps = [
        {"action": "browser_open", "url": STUDIO_URL},
        {"action": "browser_wait", "milliseconds": 3000},
        {"action": "browser_click_text", "text": "Create"},
        {"action": "browser_click_text", "text": "Upload videos"},
        {"action": "browser_wait", "milliseconds": 1500},
        {"action": "browser_click_text", "text": "Select files"},
        {"action": "browser_wait", "milliseconds": 1500},
        {"action": "browser_upload", "path": spec["path"]},
        {"action": "browser_wait", "milliseconds": 4000},
        {"action": "browser_fill", "label": "Title", "value": spec["title"]},
        {"action": "browser_fill", "label": "Description", "value": spec["description"]},
        {"action": "browser_click_text", "text": "not made for kids"},
        {"action": "browser_click_text", "text": "Next"},
        {"action": "browser_wait", "milliseconds": 1500},
        {"action": "browser_click_text", "text": "Next"},
        {"action": "browser_wait", "milliseconds": 1500},
        {"action": "browser_click_text", "text": "Next"},
        {"action": "browser_wait", "milliseconds": 1500},
        {"action": "browser_click_role", "name": visibility.capitalize(), "role": "RadioButton"},
        {"action": "browser_wait", "milliseconds": PROCESSING_WAIT_MS},
        {"action": "browser_click_text", "text": "Save" if visibility == "private" else "Publish"},
    ]
    return steps


def failure_message(result, steps):
    """Say plainly how far the upload got. Nothing is published before the final step.

    computer_task numbers failed_step from 1, so the final step is len(steps).
    """
    index = result.get("failed_step")
    error = str(result.get("error") or "the step failed")
    action = result.get("failed_action", "unknown")
    if isinstance(index, int) and index >= len(steps):
        return ("The upload stopped at its final step (" + str(action) + "): " + error
                + ". Check YouTube Studio before trying again, because the video may already be saved.")
    where = ("step %d (%s)" % (index, action)) if isinstance(index, int) else "a step"
    return "Nothing was published. The upload stopped at " + where + ": " + error + "."
