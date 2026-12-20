import os
import time
import logging
import wave
from functools import lru_cache
from pathlib import Path
from eventlet import tpool
from pymongo import ReturnDocument
from client import colttsmeme, colpointtransactions, colsoundactions
from routes import refund_failed_action

MAX_TTS_ATTEMPTS = 3
MAX_TTS_MESSAGES = 5
TTS_AUDIO_EXTENSIONS = {".mp3", ".wav"}
PIPER_LANGUAGE_LOCALES = {
    "en": ("en_US", "en_GB"),
    "pl": ("pl_PL",),
    "de": ("de_DE",),
    "fr": ("fr_FR",),
    "es": ("es_ES", "es_AR", "es_MX"),
    "it": ("it_IT",),
    "ja": ("ja_JP",),
    "zh": ("zh_CN",),
    "ko": ("ko_KR",),
    "hi": ("hi_IN",),
    "ru": ("ru_RU",),
    "cs": ("cs_CZ",),
}


def piper_model_directory():
    configured_directory = os.getenv("ATS_PIPER_MODEL_DIR")
    if configured_directory:
        return Path(configured_directory).expanduser()
    return Path.home() / ".cache" / "annoy-the-streamer" / "piper"


def resolve_piper_model(language, model_directory):
    locales = PIPER_LANGUAGE_LOCALES.get(language)
    if not locales:
        raise ValueError(f"Unsupported TTS language: {language}")

    model_directory = Path(model_directory)
    for locale in locales:
        models = sorted(model_directory.rglob(f"{locale}-*.onnx"))
        for model_path in models:
            if model_path.with_suffix(model_path.suffix + ".json").is_file():
                return model_path

    raise FileNotFoundError(
        f"No Piper voice model is installed for {language} in {model_directory}"
    )


@lru_cache(maxsize=1)
def _load_piper_voice(model_path):
    from piper import PiperVoice

    return PiperVoice.load(model_path, download_dir=Path(model_path).parent)


def _synthesize_piper_wav(text, model_path, output_path):
    voice = _load_piper_voice(str(model_path))
    with wave.open(str(output_path), "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)


def synthesize_piper_wav(text, model_path, output_path):
    tpool.execute(_synthesize_piper_wav, text, str(model_path), str(output_path))


def _unlink_if_exists(filepath):
    try:
        filepath.unlink()
    except FileNotFoundError:
        pass


def prune_tts_messages(tts_folder):
    collection = colttsmeme
    tts_folder = Path(tts_folder)
    documents = list(collection.find(
        {
            "created": "yes",
            "filepath": {"$type": "string", "$ne": ""},
        },
        {"_id": 1, "filepath": 1},
    ).sort("_id", 1))

    retained = []
    referenced_files = set()
    for document in documents:
        filename = Path(document["filepath"].replace("\\", "/")).name
        filename_path = Path(filename)
        expected_stem = f"{document['_id']}_tts"
        if (
            filename_path.stem != expected_stem
            or filename_path.suffix.lower() not in TTS_AUDIO_EXTENSIONS
        ):
            logging.error("Unexpected TTS filepath for message %s", document["_id"])
            continue

        filepath = tts_folder / filename
        referenced_files.add(filename)
        if filepath.is_file():
            retained.append((document, filepath))
        else:
            collection.update_one(
                {
                    "_id": document["_id"],
                    "created": "yes",
                    "filepath": document["filepath"],
                },
                {"$set": {"done": True}, "$unset": {"filepath": ""}},
            )

    for document, filepath in retained[:-MAX_TTS_MESSAGES]:
        try:
            _unlink_if_exists(filepath)
        except FileNotFoundError:
            pass
        except OSError:
            logging.exception("Failed deleting old TTS file: %s", filepath)
            continue

        collection.update_one(
            {
                "_id": document["_id"],
                "created": "yes",
                "filepath": document["filepath"],
            },
            {"$set": {"done": True}, "$unset": {"filepath": ""}},
        )
        logging.warning("Deleted old TTS file: %s", filepath)

    for extension in TTS_AUDIO_EXTENSIONS:
        for filepath in tts_folder.glob(f"*_tts{extension}"):
            if filepath.name not in referenced_files:
                try:
                    _unlink_if_exists(filepath)
                except OSError:
                    logging.exception("Failed deleting unreferenced TTS file: %s", filepath)

    remaining_files = [
        filepath
        for extension in TTS_AUDIO_EXTENSIONS
        for filepath in tts_folder.glob(f"*_tts{extension}")
    ]
    if len(remaining_files) > MAX_TTS_MESSAGES:
        raise RuntimeError(
            f"TTS retention left {len(remaining_files)} files; "
            f"maximum is {MAX_TTS_MESSAGES}"
        )


def process_next_tts_message(tts_folder, socketio, model_directory=None):
    claimed = colttsmeme.find_one_and_update(
        {
            "created": "no",
            "$or": [
                {"attempts": {"$exists": False}},
                {"attempts": {"$lt": MAX_TTS_ATTEMPTS}},
            ],
        },
        {"$set": {"created": "in_progress"}, "$inc": {"attempts": 1}},
        sort=[("_id", 1)],
        return_document=ReturnDocument.BEFORE,
    )
    if not claimed:
        return False

    tts_id = str(claimed["_id"])
    attempt = claimed.get("attempts", 0) + 1
    text = claimed.get("text", "")
    language = claimed.get("language", "en")
    model_directory = Path(model_directory) if model_directory else piper_model_directory()
    filepath = Path(tts_folder) / f"{tts_id}_tts.wav"
    temporary_filepath = filepath.with_name(f".{filepath.name}.{attempt}.tmp")
    db_filepath = f"sounds/tts/{filepath.name}"

    try:
        model_path = resolve_piper_model(language, model_directory)
        synthesize_piper_wav(text, model_path, temporary_filepath)
        os.replace(temporary_filepath, filepath)
        colttsmeme.update_one(
            {"_id": claimed["_id"]},
            {
                "$set": {"filepath": db_filepath, "created": "yes"},
                "$unset": {"last_error": ""},
            },
        )
        logging.warning("TTS generated: %s", db_filepath)
    except Exception as error:
        try:
            _unlink_if_exists(temporary_filepath)
        except OSError:
            logging.exception("Failed removing incomplete TTS file: %s", temporary_filepath)
        terminal_failure = attempt >= MAX_TTS_ATTEMPTS
        update = {
            "$set": {
                "created": "failed" if terminal_failure else "no",
                "last_error": str(error),
            }
        }
        if terminal_failure:
            update["$set"]["done"] = True
            update["$set"]["state"] = "failed"
            if claimed.get("charged") and claimed.get("point_cost", 0):
                update["$set"]["refund_status"] = "pending"
        colttsmeme.update_one({"_id": claimed["_id"]}, update)
        if terminal_failure and claimed.get("charged") and claimed.get("point_cost", 0):
            failed_action = colttsmeme.find_one({"_id": claimed["_id"]})
            if failed_action:
                refund_failed_action(failed_action, colttsmeme, socketio)
        logging.error(
            "TTS generation %s for ID %s on attempt %s/%s: %s",
            "abandoned" if terminal_failure else "failed",
            tts_id,
            attempt,
            MAX_TTS_ATTEMPTS,
            error,
        )

    try:
        prune_tts_messages(tts_folder)
    except Exception:
        logging.exception("Could not enforce TTS retention")
    return True


def start_tts_worker(socketio, poll_sleep=2.0):
    """
    Starts the TTS worker in a background task using SocketIO.
    Handles generating TTS files, updating MongoDB, pruning old files,
    and emitting events to all connected clients.
    """
    worker_setting = os.getenv("ATS_TTS_WORKER_ENABLED", "true").strip().lower()
    if worker_setting in {"0", "false", "no", "off"}:
        logging.warning("TTS worker disabled by ATS_TTS_WORKER_ENABLED")
        return
    if worker_setting not in {"1", "true", "yes", "on"}:
        raise ValueError("ATS_TTS_WORKER_ENABLED must be a boolean value")

    def worker():
        tts_folder = Path(__file__).resolve().parent.parent / "public" / "sounds" / "tts"
        model_directory = piper_model_directory()
        os.makedirs(tts_folder, exist_ok=True)
        logging.warning(
            "TTS worker started; output directory: %s; Piper models: %s",
            tts_folder,
            model_directory,
        )

        try:
            prune_tts_messages(tts_folder)
        except Exception:
            logging.exception("Could not enforce TTS retention at startup")

        while True:
            try:
                pending_refund = colttsmeme.find_one({
                    "created": "failed",
                    "point_cost": {"$gt": 0},
                    "refund_status": {"$ne": "refunded"},
                })
                if pending_refund:
                    refund_failed_action(pending_refund, colttsmeme, socketio)
                pending_sound_refund = colsoundactions.find_one({
                    "state": "failed",
                    "point_cost": {"$gt": 0},
                    "refund_status": {"$ne": "refunded"},
                })
                if pending_sound_refund:
                    refund_failed_action(pending_sound_refund, colsoundactions, socketio)
                legacy_sound_refund = colpointtransactions.find_one({
                    "action_type": "soundmeme",
                    "file": {"$exists": True},
                    "state": "failed",
                    "point_cost": {"$gt": 0},
                    "refund_status": {"$ne": "refunded"},
                })
                if legacy_sound_refund:
                    refund_failed_action(legacy_sound_refund, colpointtransactions, socketio)

                if not process_next_tts_message(tts_folder, socketio, model_directory):
                    time.sleep(poll_sleep)
                    continue

            except Exception as e:
                logging.error(f"TTS worker loop failed: {e}")
                time.sleep(poll_sleep)

    # Start worker as a SocketIO background task (correct context for emit)
    socketio.start_background_task(worker)